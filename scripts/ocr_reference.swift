// OCR reference images with bounding boxes using macOS Vision.
// Usage: swift scripts/ocr_reference.swift image1.jpg image2.jpg ...
import Foundation
import Vision
import AppKit

let args = CommandLine.arguments
guard args.count > 1 else {
    print("usage: swift ocr_reference.swift <images...>")
    exit(1)
}

for path in args[1...] {
    guard let img = NSImage(contentsOfFile: path),
          let tiff = img.tiffRepresentation,
          let bitmap = NSBitmapImageRep(data: tiff),
          let cg = bitmap.cgImage else {
        print("!! could not load \(path)")
        continue
    }
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = true
    let handler = VNImageRequestHandler(cgImage: cg, options: [:])
    do { try handler.perform([request]) } catch {
        print("!! OCR failed for \(path): \(error)")
        continue
    }
    print("=== \(path) (\(cg.width)x\(cg.height)) ===")
    if let results = request.results {
        for obs in results {
            if let cand = obs.topCandidates(1).first {
                let b = obs.boundingBox // normalized, origin bottom-left
                let x = Int(b.origin.x * CGFloat(cg.width))
                let y = Int((1 - b.origin.y - b.height) * CGFloat(cg.height))
                let w = Int(b.width * CGFloat(cg.width))
                let h = Int(b.height * CGFloat(cg.height))
                print("[x=\(x) y=\(y) w=\(w) h=\(h)] \(cand.string)")
            }
        }
    }
}