// An SVG drawn into a square PNG by macOS's own SVG renderer (as mac/icon/render.swift draws the icon's layers), for
// site/icons.py:
//
//   swift icon-png.swift IN.svg PIXELS OUT.png

import AppKit

let args = CommandLine.arguments
guard args.count == 4, let px = Int(args[2]) else {
    print("swift icon-png.swift IN.svg PIXELS OUT.png")
    exit(2)
}
guard let image = NSImage(contentsOf: URL(fileURLWithPath: args[1])),
      image.representations.first.map({ "\(type(of: $0))".contains("SVG") }) == true
else {
    FileHandle.standardError.write("\(args[1]) isn't an SVG that macOS can draw\n".data(using: .utf8)!)
    exit(1)
}
let cg = CGContext(data: nil, width: px, height: px, bitsPerComponent: 8, bytesPerRow: 0,
                   space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
cg.interpolationQuality = .high
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = NSGraphicsContext(cgContext: cg, flipped: false)
image.draw(in: NSRect(x: 0, y: 0, width: px, height: px), from: .zero, operation: .copy, fraction: 1)
NSGraphicsContext.restoreGraphicsState()
let png = NSBitmapImageRep(cgImage: cg.makeImage()!).representation(using: .png, properties: [:])!
try! png.write(to: URL(fileURLWithPath: args[3]))
