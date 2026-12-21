import CryptoKit
import Foundation

/// Cross-platform immutable UTF-8/NFC file naming helpers.
/// Generates one canonical human-readable stem at recording creation (`t = 0`)
/// and validates local track basenames across macOS and server ingestion.
public enum RecordingFileNaming {
    public static let defaultContext = "Запись"
    public static let legacyTranscriptionFileName = "meeting-transcription.wav"
    public static let legacyReviewFileName = "meeting-review.m4a"
    public static let maxContextUTF8Bytes = 80
    public static let maxFileStemUTF8Bytes = 140
    public static let maxTrackFileNameUTF8Bytes = 200

    private static let windowsReservedNames: Set<String> = {
        var names: Set<String> = ["con", "prn", "aux", "nul"]
        for index in 1...9 {
            names.insert("com\(index)")
            names.insert("lpt\(index)")
        }
        return names
    }()

    private static let forbiddenFilenameScalars = Set<UInt32>([
        0x2F, // /
        0x5C, // \
        0x3A, // :
        0x2A, // *
        0x3F, // ?
        0x22, // "
        0x3C, // <
        0x3E, // >
        0x7C, // |
        0x27, // '
    ])

    public static func containsUnsafePattern(_ value: String) -> Bool {
        let lowered = value.lowercased()
        if lowered.contains("http://") ||
            lowered.contains("https://") ||
            lowered.contains("file://") ||
            lowered.contains("ftp://") ||
            lowered.contains("mailto:") ||
            lowered.contains("ws://") ||
            lowered.contains("wss://") ||
            lowered.contains("www.") ||
            lowered.contains("token=") ||
            lowered.contains("api_key=") ||
            lowered.contains("x-amz-") ||
            lowered.contains("pwd=") ||
            lowered.contains("passcode") ||
            lowered.contains("password") ||
            lowered.contains("secret") ||
            lowered.contains("/users/") ||
            lowered.contains("/home/") ||
            value.contains("\u{2028}") ||
            value.contains("\u{2029}") ||
            lowered.contains("bearer ") {
            return true
        }
        if value.range(of: #"(^|[^A-Za-z0-9])[A-Za-z]:\\"#, options: .regularExpression) != nil {
            return true
        }
        if value.range(
            of: #"(^|[^A-Z0-9])sk-[A-Z0-9_-]{8,}"#,
            options: [.regularExpression, .caseInsensitive]
        ) != nil {
            return true
        }
        if value.range(
            of: #"\b(?:[A-Z0-9-]+\.)+[A-Z]{2,}/[^\s<>'"]+"#,
            options: [.regularExpression, .caseInsensitive]
        ) != nil {
            return true
        }
        return value.range(
            of: #"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}"#,
            options: [.regularExpression, .caseInsensitive]
        ) != nil
    }

    public static func sanitizeContextComponent(_ raw: String?) -> String {
        guard let raw else { return defaultContext }
        let nfc = raw.precomposedStringWithCanonicalMapping
            .trimmingCharacters(in: .whitespacesAndNewlines)
        guard !nfc.isEmpty, !containsUnsafePattern(nfc) else {
            return defaultContext
        }
        let cleaned = stripDisallowedScalars(nfc, keepDots: false)
        let truncated = truncateUTF8Bytes(cleaned, maxBytes: maxContextUTF8Bytes)
            .trimmingCharacters(in: CharacterSet(charactersIn: "._-"))
        if truncated.isEmpty || windowsReservedNames.contains(truncated.lowercased()) {
            return defaultContext
        }
        return truncated.precomposedStringWithCanonicalMapping
    }

    public static func sanitizeFileStem(_ raw: String?) -> String? {
        guard let raw else { return nil }
        let nfc = raw.precomposedStringWithCanonicalMapping
            .trimmingCharacters(in: .whitespacesAndNewlines)
        guard !nfc.isEmpty,
              !nfc.contains("/"),
              !nfc.contains("\\"),
              !nfc.contains(".."),
              !containsUnsafePattern(nfc) else {
            return nil
        }
        let cleaned = stripDisallowedScalars(nfc, keepDots: false)
        let truncated = truncateUTF8Bytes(cleaned, maxBytes: maxFileStemUTF8Bytes)
            .trimmingCharacters(in: CharacterSet(charactersIn: "._-"))
        guard !truncated.isEmpty,
              !windowsReservedNames.contains(truncated.lowercased()) else {
            return nil
        }
        return truncated.precomposedStringWithCanonicalMapping
    }

    public static func buildCanonicalFileStem(
        startedAt: Date,
        timeZone: TimeZone = .current,
        contextLabel: String?,
        directoryId: String,
        sessionId: String
    ) -> String {
        let formatter = DateFormatter()
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = timeZone
        formatter.dateFormat = "yyyy-MM-dd_HH-mm"
        let datePrefix = formatter.string(from: startedAt)
        let suffix = stableSuffix(directoryId: directoryId, sessionId: sessionId)
        var context = sanitizeContextComponent(contextLabel)
        var candidate = "\(datePrefix)_\(context)_\(suffix)"
        if candidate.utf8.count > maxFileStemUTF8Bytes {
            let overhead = datePrefix.utf8.count + suffix.utf8.count + 2
            let maxContext = max(8, maxFileStemUTF8Bytes - overhead)
            let shortened = truncateUTF8Bytes(context, maxBytes: maxContext)
                .trimmingCharacters(in: CharacterSet(charactersIn: "._-"))
            context = shortened.isEmpty ? defaultContext : shortened
            candidate = "\(datePrefix)_\(context)_\(suffix)"
        }
        return candidate.precomposedStringWithCanonicalMapping
    }

    public static func stableSuffix(directoryId: String, sessionId: String) -> String {
        let digest = SHA256.hash(data: Data("\(directoryId)|\(sessionId)".utf8))
        return digest.prefix(3).map { String(format: "%02x", $0) }.joined()
    }

    public static func isCanonicalFileStem(_ stem: String) -> Bool {
        guard sanitizeFileStem(stem) == stem else { return false }
        return stem.range(
            of: #"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}_.+_[0-9a-f]{6}$"#,
            options: .regularExpression
        ) != nil
    }

    public static func isCanonicalOrLegacyTrackFileName(
        _ rawFileName: String,
        expectedExtension: String
    ) -> Bool {
        let ext = expectedExtension.lowercased()
        let legacyName = ext == "wav" ? legacyTranscriptionFileName : legacyReviewFileName
        if rawFileName == legacyName { return true }
        guard isSafeLocalBasename(rawFileName, expectedExtension: ext) else { return false }
        let stem = String(rawFileName.dropLast(ext.count + 1))
        return isCanonicalFileStem(stem)
    }

    public static func isValidCanonicalTrackPair(
        transcriptionFileName: String,
        reviewFileName: String
    ) -> Bool {
        if transcriptionFileName == legacyTranscriptionFileName &&
            reviewFileName == legacyReviewFileName {
            return true
        }
        guard isCanonicalOrLegacyTrackFileName(transcriptionFileName, expectedExtension: "wav"),
              isCanonicalOrLegacyTrackFileName(reviewFileName, expectedExtension: "m4a")
        else {
            return false
        }
        let wavStem = String(transcriptionFileName.dropLast(4))
        let m4aStem = String(reviewFileName.dropLast(4))
        return wavStem == m4aStem && isCanonicalFileStem(wavStem)
    }

    public static func isSafeLocalBasename(
        _ rawFileName: String,
        expectedExtension: String
    ) -> Bool {
        let nfc = rawFileName.precomposedStringWithCanonicalMapping
        guard nfc == rawFileName,
              !nfc.isEmpty,
              !nfc.hasPrefix("."),
              !nfc.contains("/"),
              !nfc.contains("\\"),
              !nfc.contains(".."),
              nfc.utf8.count <= maxTrackFileNameUTF8Bytes,
              nfc.lowercased().hasSuffix(".\(expectedExtension.lowercased())") else {
            return false
        }
        let stemCount = nfc.count - expectedExtension.count - 1
        guard stemCount > 0 else { return false }
        let stem = String(nfc.prefix(stemCount))
        let stemPrefix = stem.split(separator: ".", maxSplits: 1, omittingEmptySubsequences: false)
            .first.map(String.init) ?? stem
        guard !stem.trimmingCharacters(in: CharacterSet(charactersIn: "._-")).isEmpty,
              !windowsReservedNames.contains(stem.lowercased()),
              !windowsReservedNames.contains(stemPrefix.lowercased()),
              !containsUnsafePattern(stem) else {
            return false
        }
        for scalar in nfc.unicodeScalars {
            if isDisallowedControlOrBidi(scalar) || forbiddenFilenameScalars.contains(scalar.value) {
                return false
            }
        }
        return true
    }

    private static func stripDisallowedScalars(_ value: String, keepDots: Bool) -> String {
        var result = ""
        var prevSep = false
        for scalar in value.precomposedStringWithCanonicalMapping.unicodeScalars {
            if isDisallowedControlOrBidi(scalar) || forbiddenFilenameScalars.contains(scalar.value) {
                if !prevSep {
                    result.append("_")
                    prevSep = true
                }
                continue
            }
            if CharacterSet.whitespacesAndNewlines.contains(scalar) || scalar.value == 0x5F || scalar.value == 0x2D {
                let sep: Character = scalar.value == 0x2D ? "-" : "_"
                if !prevSep {
                    result.append(sep)
                    prevSep = true
                }
                continue
            }
            if scalar.value == 0x2E && keepDots {
                if result.last == "." { continue }
                result.append(".")
                prevSep = false
                continue
            }
            if isAllowedLetterNumberOrMark(scalar) {
                result.unicodeScalars.append(scalar)
                prevSep = false
            } else if !prevSep {
                result.append("_")
                prevSep = true
            }
        }
        while result.contains("__") {
            result = result.replacingOccurrences(of: "__", with: "_")
        }
        while result.contains("--") {
            result = result.replacingOccurrences(of: "--", with: "-")
        }
        return result.trimmingCharacters(in: CharacterSet(charactersIn: "._-"))
    }

    private static func isDisallowedControlOrBidi(_ scalar: Unicode.Scalar) -> Bool {
        let v = scalar.value
        if v < 0x20 || v == 0x7F || (v >= 0x80 && v <= 0x9F) {
            return true
        }
        switch v {
        case 0x200E...0x200F, 0x202A...0x202E, 0x2066...0x2069, 0xFEFF:
            return true
        default:
            return !scalar.properties.isDefaultIgnorableCodePoint ? false : (v != 0x200D)
        }
    }

    private static func isAllowedLetterNumberOrMark(_ scalar: Unicode.Scalar) -> Bool {
        switch scalar.properties.generalCategory {
        case .uppercaseLetter, .lowercaseLetter, .titlecaseLetter, .modifierLetter, .otherLetter,
             .decimalNumber, .letterNumber, .otherNumber,
             .nonspacingMark, .spacingMark, .enclosingMark:
            return true
        default:
            return false
        }
    }

    private static func truncateUTF8Bytes(_ value: String, maxBytes: Int) -> String {
        guard value.utf8.count > maxBytes else { return value }
        var kept = ""
        var used = 0
        for character in value {
            let chunk = String(character)
            let chunkBytes = chunk.utf8.count
            if used + chunkBytes > maxBytes { break }
            kept.append(chunk)
            used += chunkBytes
        }
        return kept.precomposedStringWithCanonicalMapping
    }
}
