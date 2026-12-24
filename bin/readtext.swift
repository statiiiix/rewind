// Prints the text visible in each image, using macOS's built-in recogniser.
import Foundation
import Vision
var seen = Set<String>()
for path in CommandLine.arguments.dropFirst() {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    if #available(macOS 13.0, *) { request.automaticallyDetectsLanguage = true }
    try? VNImageRequestHandler(url: URL(fileURLWithPath: path)).perform([request])
    for item in request.results ?? [] {
        guard let best = item.topCandidates(1).first, best.confidence >= 0.4 else { continue }
        if seen.insert(best.string.lowercased()).inserted { print(best.string) }
    }
}
