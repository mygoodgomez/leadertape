// Draws Leadertape.icon flat, without Liquid Glass, at every size iconutil wants, into an .iconset folder: the icon
// for a Mac whose build has only the Command Line Tools (no actool), run by make.sh, beside it:
//
//   swift render.swift Leadertape.icon OUT.iconset
//
// What it reads of icon.json: the background's colour (its fill, `solid`, as it is in the default appearance) and
// the groups' layers, back to front, each layer's SVG drawn in its own colours with the opacity it has by default,
// hidden ones left out. Everything else there (fills of other appearances, glass, shadows, translucency) is Liquid
// Glass's, and has no flat equivalent. So keep each layer's default colour in its SVG, not in icon.json.
//
// The SVGs are drawn by macOS's own SVG renderer (NSImage, as Finder and Quick Look draw SVGs), at each size from
// the SVGs themselves, not scaled down from the biggest. As a pre-Tahoe icon: the 1024 canvas, the plate the 824
// square in its middle (the .icon's 1024 drawn into it), cut to its continuous corners, a soft shadow under it.

import AppKit

let args = CommandLine.arguments
guard args.count == 3 else {
    print("swift render.swift ICON.icon OUT.iconset")
    exit(2)
}
let doc = URL(fileURLWithPath: args[1])
let out = URL(fileURLWithPath: args[2])

func fail(_ s: String) -> Never {
    FileHandle.standardError.write("\(doc.lastPathComponent): \(s)\n".data(using: .utf8)!)
    exit(1)
}

guard let data = try? Data(contentsOf: doc.appendingPathComponent("icon.json")),
      let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
else { fail("has no icon.json that can be read") }

/// A property as it is by default: `key` itself, or the `key-specializations` entry with no appearance.
func byDefault(_ d: [String: Any], _ key: String) -> Any? {
    if let v = d[key] { return v }
    let specs = d["\(key)-specializations"] as? [[String: Any]] ?? []
    return specs.first { $0["appearance"] == nil }?["value"]
}

/// Icon Composer's colours: "srgb:r,g,b,a" (or extended-srgb, display-p3), "gray:w,a" (or extended-gray).
func color(_ s: String) -> CGColor {
    let parts = s.split(separator: ":")
    guard parts.count == 2 else { fail("has a colour it can't read: \(s)") }
    let c = parts[1].split(separator: ",").compactMap { Double($0).map { CGFloat($0) } }
    switch (parts[0], c.count) {
    case ("srgb", 4), ("extended-srgb", 4): return CGColor(srgbRed: c[0], green: c[1], blue: c[2], alpha: c[3])
    case ("display-p3", 4): return CGColor(colorSpace: CGColorSpace(name: CGColorSpace.displayP3)!, components: c)!
    case ("gray", 2), ("extended-gray", 2): return CGColor(gray: c[0], alpha: c[1])
    default: fail("has a colour it can't read: \(s)")
    }
}

guard let fill = byDefault(json, "fill") as? [String: Any], let solid = fill["solid"] as? String else {
    fail("has no solid fill for its background: give it one (a gradient has no flat equivalent here)")
}
let background = color(solid)

// The layers, back to front: groups and layers are listed front to back.
var layers: [(image: NSImage, opacity: CGFloat)] = []
for group in (json["groups"] as? [[String: Any]] ?? []).reversed() where byDefault(group, "hidden") as? Bool != true {
    let groupOpacity = byDefault(group, "opacity") as? Double ?? 1
    for layer in (group["layers"] as? [[String: Any]] ?? []).reversed() where byDefault(layer, "hidden") as? Bool != true {
        guard let name = layer["image-name"] as? String else { continue }
        let url = doc.appendingPathComponent("Assets").appendingPathComponent(name)
        guard let text = try? String(contentsOf: url, encoding: .utf8) else { fail("Assets/\(name) can't be read") }
        // What macOS's renderer would leave out, or draw wrong, without a word.
        if text.contains("<filter") || text.contains("filter=") {
            fail("Assets/\(name) has a filter, which macOS's SVG renderer doesn't draw (and Liquid Glass draws its own shadows)")
        }
        if text.range(of: #"rgba?\([0-9.%\s]+/"#, options: .regularExpression) != nil {
            fail("Assets/\(name) has a colour as rgb(… / …), which macOS's SVG renderer draws opaque: use hex and fill-opacity")
        }
        guard let image = NSImage(contentsOf: url), image.representations.first.map({ "\(type(of: $0))".contains("SVG") }) == true,
              image.size == NSSize(width: 1024, height: 1024)
        else { fail("Assets/\(name) isn't an SVG of 1024 × 1024 that macOS can draw") }
        layers.append((image, CGFloat(groupOpacity * (byDefault(layer, "opacity") as? Double ?? 1))))
    }
}
guard !layers.isEmpty else { fail("has no layers") }

// The plate's outline, Apple's pre-Tahoe icon grid: the 824 square in the middle of the 1024, its corners continuous
// ("squircle"), of radius 185.4. Drawn by the same renderer, to cut the layers to it.
let plateSVG = #"""
<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024"><path d="M383.41 100H640.59C722.19 100 763 100 799.79 112.14L806.92 113.89C854.88 131.34 892.66 169.12 910.11 217.08L911.86 224.21C924 261 924 301.81 924 383.41V640.59C924 722.19 924 763 911.86 799.79L910.11 806.92C892.66 854.88 854.88 892.66 806.92 910.11L799.79 911.86C763 924 722.19 924 640.59 924H383.41C301.81 924 261 924 224.21 911.86L217.08 910.11C169.12 892.66 131.34 854.88 113.89 806.92L112.14 799.79C100 763 100 722.19 100 640.59V383.41C100 301.81 100 261 112.14 224.21L113.89 217.08C131.34 169.12 169.12 131.34 217.08 113.89L224.21 112.14C261 100 301.81 100 383.41 100Z"/></svg>
"""#
let plate = NSImage(data: plateSVG.data(using: .utf8)!)!

/// The icon at `px` × `px`: the background and the layers on the plate, cut to its outline, with its shadow.
func render(_ px: Int) -> Data {
    let k = CGFloat(px) / 1024
    let cg = CGContext(data: nil, width: px, height: px, bitsPerComponent: 8, bytesPerRow: 0,
                       space: CGColorSpace(name: CGColorSpace.sRGB)!,
                       bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    cg.interpolationQuality = .high
    // A shadow's size isn't scaled with the drawing: given here in this size's pixels. 10 down and 20 soft at 1024,
    // a third black. (Upward is positive in this context, so down is negative.)
    cg.setShadow(offset: CGSize(width: 0, height: -10 * k), blur: 20 * k,
                 color: CGColor(srgbRed: 0, green: 0, blue: 0, alpha: 0.3))
    cg.beginTransparencyLayer(auxiliaryInfo: nil)                 // so the shadow is the whole plate's
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(cgContext: cg, flipped: false)
    let plateRect = NSRect(x: 100 * k, y: 100 * k, width: 824 * k, height: 824 * k)
    cg.setFillColor(background)
    cg.fill(plateRect)
    for (image, opacity) in layers {
        image.draw(in: plateRect, from: .zero, operation: .sourceOver, fraction: opacity)
    }
    plate.draw(in: NSRect(x: 0, y: 0, width: px, height: px), from: .zero, operation: .destinationIn, fraction: 1)
    NSGraphicsContext.restoreGraphicsState()
    cg.endTransparencyLayer()
    let rep = NSBitmapImageRep(cgImage: cg.makeImage()!)
    return rep.representation(using: .png, properties: [:])!
}

try? FileManager.default.removeItem(at: out)
try! FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
// iconutil's names: each size in points, at 1× and 2×.
for points in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let name = "icon_\(points)x\(points)\(scale == 2 ? "@2x" : "").png"
        try! render(points * scale).write(to: out.appendingPathComponent(name))
    }
}
