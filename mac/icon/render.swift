// Draws the icon's SVG at every size iconutil wants, into an .iconset folder (run by make.sh, beside it):
//
//   swift render.swift Leadertape.svg OUT.iconset
//
// The SVG is drawn by macOS's own SVG renderer (NSImage, as Finder and Quick Look draw SVGs), at each size from the
// SVG itself, not scaled down from the biggest. That renderer draws no filters, so the plate's shadow is drawn here,
// as Apple's icon grid has it: straight down, soft, under the plate's outline (and not under the mark on it).

import AppKit

let args = CommandLine.arguments
guard args.count == 3 else {
    print("swift render.swift ICON.svg OUT.iconset")
    exit(2)
}
let svg = URL(fileURLWithPath: args[1])
let out = URL(fileURLWithPath: args[2])

func fail(_ s: String) -> Never {
    FileHandle.standardError.write("\(svg.lastPathComponent): \(s)\n".data(using: .utf8)!)
    exit(1)
}

// What macOS's renderer would leave out without a word.
guard let text = try? String(contentsOf: svg, encoding: .utf8) else { fail("can't be read") }
if text.contains("<filter") || text.contains("filter=") {
    fail("has a filter, which macOS's SVG renderer doesn't draw: leave the shadow to render.swift")
}
if text.range(of: #"rgba?\([0-9.%\s]+/"#, options: .regularExpression) != nil {
    fail("has a colour as rgb(… / …), which macOS's SVG renderer draws without its transparency: use hex and fill-opacity")
}
guard let image = NSImage(contentsOf: svg), image.representations.first.map({ "\(type(of: $0))".contains("SVG") }) == true,
      image.size == NSSize(width: 1024, height: 1024)
else { fail("isn't an SVG of 1024 × 1024 that macOS can draw") }

/// The icon at `px` × `px`: the SVG, with the plate's shadow under it.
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
    cg.beginTransparencyLayer(auxiliaryInfo: nil)                 // so the shadow is the whole icon's, not each shape's
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(cgContext: cg, flipped: false)
    image.draw(in: NSRect(x: 0, y: 0, width: px, height: px))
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
