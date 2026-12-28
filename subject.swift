// 找人脸和画面主体，输出归一化方框 JSON（原点左上）
import Foundation
import Vision
if CommandLine.arguments[1] == "--ocr" {   // 逐张做文字识别，每张输出一行 JSON 数组
  for p in CommandLine.arguments.dropFirst(2) {
    let r = VNRecognizeTextRequest(); r.recognitionLevel = .accurate; r.recognitionLanguages = ["zh-Hans", "en-US"]; r.usesLanguageCorrection = false
    try? VNImageRequestHandler(url: URL(fileURLWithPath: p)).perform([r])
    print(String(data: try! JSONSerialization.data(withJSONObject: (r.results ?? []).compactMap { $0.topCandidates(1).first?.string }), encoding: .utf8)!)
  }
  exit(0)
}
let u = URL(fileURLWithPath: CommandLine.arguments[1])
let f = VNDetectFaceRectanglesRequest(), s = VNGenerateAttentionBasedSaliencyImageRequest(), a = VNRecognizeAnimalsRequest()
let h = VNImageRequestHandler(url: u)
for r in [f, s, a] as [VNRequest] { try? h.perform([r]) }
func b(_ r: CGRect) -> [Double] { [r.minX, 1 - r.maxY, r.width, r.height].map { Double($0) } }
let o: [String: Any] = ["faces": (f.results ?? []).map { b($0.boundingBox) }, "animals": (a.results ?? []).map { b($0.boundingBox) },
  "main": ((s.results?.first as? VNSaliencyImageObservation)?.salientObjects ?? []).map { b($0.boundingBox) }]
print(String(data: try! JSONSerialization.data(withJSONObject: o), encoding: .utf8)!)
