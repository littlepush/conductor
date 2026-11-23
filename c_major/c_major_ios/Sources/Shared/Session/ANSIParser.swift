import Foundation
import UIKit

/// The color spaces ANSI SGR sequences address (design §3.2: the terminal
/// shows ANSI colors correctly). Standard covers the 8 base colors and the
/// 8 bright ones; palette is the xterm 256-entry table; rgb is truecolor.
enum ANSIColor: Equatable, Sendable {
    case standard(Int)
    case palette(Int)
    case rgb(UInt8, UInt8, UInt8)
}

/// The character attributes one SGR sequence group carries. The parser
/// holds the current style across feed calls — a chunk can end mid-sequence
/// or change only some attributes for the next chunk.
struct ANSISTyle: Equatable, Sendable {
    var foreground: ANSIColor?
    var background: ANSIColor?
    var bold = false
    var faint = false
    var italic = false
    var underline = false
    var strikethrough = false
    var reverse = false

    static let plain = ANSISTyle()
}

/// One styled run of terminal text.
struct ANSITextRun: Equatable, Sendable {
    var text: String
    var style: ANSISTyle
}

/// Splits terminal output into styled runs: SGR (`ESC [ … m`) sequences
/// set the attributes of the text that follows; every other escape
/// sequence (cursor movement, OSC titles, charsets) is stripped — a plain
/// text view cannot honor them, and showing their bytes would garble the
/// output. C0 controls other than the line feed are dropped.
///
/// The parser is incremental: `feed` accepts the output as it arrives
/// (PTY chunks split anywhere) and the runs it returns cover only the
/// text fed since the last call. `flush` ends the final run — call it
/// when the connection ends, never between chunks.
struct ANSIParser {
    private enum EscapeState {
        /// Plain text.
        case none
        /// After a lone ESC, waiting for the sequence kind.
        case escape
        /// Inside a CSI sequence (`ESC […`), collecting the parameters.
        case csi(String)
        /// Inside an OSC string (`ESC ]…`), which BEL or ESC-\ ends.
        case osc
        /// After `ESC (` / `ESC )` — the next scalar picks the charset.
        case charset
    }

    private var style = ANSISTyle()
    private var state: EscapeState = .none
    private var pending = String()

    /// The style carried into the next feed (test seam).
    var currentStyle: ANSISTyle { style }

    /// Consumes one output chunk and returns its styled runs.
    mutating func feed(_ chunk: String) -> [ANSITextRun] {
        var runs: [ANSITextRun] = []
        for scalar in chunk.unicodeScalars {
            step(scalar, into: &runs)
        }
        _ = finishRunIfNeeded(into: &runs)
        return runs
    }

    /// Ends the open run; a partially received escape sequence is dropped
    /// (the connection ended before the sequence could complete).
    mutating func flush() -> [ANSITextRun] {
        var runs: [ANSITextRun] = []
        _ = finishRunIfNeeded(into: &runs)
        state = .none
        pending = ""
        return runs
    }

    private mutating func step(_ scalar: Unicode.Scalar, into runs: inout [ANSITextRun]) {
        switch state {
        case .none:
            switch scalar {
            case "\u{1B}":
                _ = finishRunIfNeeded(into: &runs) // a style boundary
                state = .escape
            case "\n":
                pending.unicodeScalars.append(scalar)
            case let control where scalar.value < 0x20 || scalar.value == 0x7F:
                break // other C0 controls carry no display meaning here
            default:
                pending.unicodeScalars.append(scalar)
            }
        case .escape:
            switch scalar {
            case "[":
                state = .csi("")
            case "]":
                state = .osc
            case "(", ")":
                state = .charset
            case "\u{1B}":
                state = .escape
            default:
                state = .none
            }
        case .charset:
            state = .none
        case .csi(let collected):
            if 0x40...0x7E ~= scalar.value {
                // The final byte names the command; only SGR ('m') styles.
                if scalar == "m" {
                    applySGR(collected)
                }
                state = .none
            } else if scalar.value >= 0x20, collected.count < 64 {
                state = .csi(collected + String(scalar))
            } else {
                // Malformed or oversized sequence: drop it whole.
                state = .none
            }
        case .osc:
            switch scalar {
            case "\u{07}":
                state = .none
            case "\u{1B}":
                state = .escape
            default:
                break
            }
        }
    }

    /// Closes the open text run when a style boundary (or the feed's end)
    /// needs it. Returns true when a run was emitted.
    private mutating func finishRunIfNeeded(into runs: inout [ANSITextRun]) -> Bool {
        guard !pending.isEmpty else { return false }
        runs.append(ANSITextRun(text: pending, style: style))
        pending = ""
        return true
    }

    /// Applies one SGR sequence's parameters (empty resets). Handles the
    /// `38;5;N` / `38;2;R;G;B` semicolon forms and their `38:5:N` /
    /// `38:2:R:G:B` colon spellings.
    private mutating func applySGR(_ params: String) {
        if params.isEmpty {
            style = .plain
            return
        }
        let parts = params.split(separator: ";", omittingEmptySubsequences: false).map(String.init)
        var index = 0
        while index < parts.count {
            let part = parts[index]
            // The colon form keeps one part per sequence: "38:2:1:2:3".
            let colonParts = part.split(separator: ":", omittingEmptySubsequences: false).map(String.init)
            if colonParts.count > 1, let code = Int(colonParts[0]), code == 38 || code == 48 {
                if let color = Self.extendedColor(from: colonParts, offset: 1) {
                    setColor(code, color.value, colonParts.count - 1, &index)
                }
                index += 1
                continue
            }
            guard let code = Int(colonParts[0]) else {
                index += 1
                continue
            }
            switch code {
            case 0: style = .plain
            case 1: style.bold = true
            case 2: style.faint = true
            case 3: style.italic = true
            case 4: style.underline = true
            case 9: style.strikethrough = true
            case 21, 22: style.bold = false; style.faint = false
            case 23: style.italic = false
            case 24: style.underline = false
            case 29: style.strikethrough = false
            case 7: style.reverse = true
            case 27: style.reverse = false
            case 39: style.foreground = nil
            case 49: style.background = nil
            case 30...37: style.foreground = .standard(code - 30)
            case 90...97: style.foreground = .standard(code - 90 + 8)
            case 40...47: style.background = .standard(code - 40)
            case 100...107: style.background = .standard(code - 100 + 8)
            case 38, 48:
                // The semicolon form reads the sub-params from the next
                // parts; the offset tells how many parts were consumed.
                if let color = Self.extendedColor(from: parts, offset: index + 1) {
                    setColor(code, color.value, color.consumed, &index)
                }
            default:
                break
            }
            index += 1
        }
    }

    private mutating func setColor(_ code: Int, _ color: ANSIColor, _ consumed: Int, _ index: inout Int) {
        if code == 38 {
            style.foreground = color
        } else {
            style.background = color
        }
        index += consumed
    }

    /// Reads an extended color at `offset`: `5;N` (palette) or
    /// `2;R;G;B` (truecolor). Returns the color and how many extra parts
    /// it consumed; nil when the shape is not one of those.
    private static func extendedColor(from parts: [String], offset: Int) -> (value: ANSIColor, consumed: Int)? {
        guard offset < parts.count, let kind = Int(parts[offset]) else { return nil }
        if kind == 5, offset + 1 < parts.count, let entry = Int(parts[offset + 1]), 0...255 ~= entry {
            return (.palette(entry), 2)
        }
        if kind == 2, offset + 3 < parts.count,
           let red = UInt8(parts[offset + 1]), let green = UInt8(parts[offset + 2]), let blue = UInt8(parts[offset + 3]) {
            return (.rgb(red, green, blue), 4)
        }
        return nil
    }
}

/// Maps parsed runs to an attributed string the terminal text view
/// renders: fonts, the resolved colors (reverse swaps the pair) and the
/// text decorations. The unstyled default is a light gray on the dark
/// output surface.
enum ANSIAttributed {
    /// The xterm default 16-color palette plus the 256-color cube.
    static func color(_ color: ANSIColor) -> UIColor {
        switch color {
        case .standard(let index):
            return standardPalette[min(max(index, 0), 15)]
        case .palette(let entry):
            return paletteColor(entry)
        case .rgb(let red, let green, let blue):
            return UIColor(red: CGFloat(red) / 255, green: CGFloat(green) / 255, blue: CGFloat(blue) / 255, alpha: 1)
        }
    }

    /// The base 8 in their xterm order, then the bright 8.
    static let standardPalette: [UIColor] = [
        UIColor(red: 0, green: 0, blue: 0, alpha: 1),                    // black
        UIColor(red: 0.80, green: 0.22, blue: 0.22, alpha: 1),           // red
        UIColor(red: 0.22, green: 0.75, blue: 0.27, alpha: 1),           // green
        UIColor(red: 0.85, green: 0.62, blue: 0.18, alpha: 1),           // yellow
        UIColor(red: 0.26, green: 0.44, blue: 0.88, alpha: 1),           // blue
        UIColor(red: 0.66, green: 0.31, blue: 0.82, alpha: 1),           // magenta
        UIColor(red: 0.22, green: 0.72, blue: 0.72, alpha: 1),           // cyan
        UIColor(red: 0.85, green: 0.85, blue: 0.85, alpha: 1),           // white
        UIColor(red: 0.38, green: 0.38, blue: 0.38, alpha: 1),           // bright black
        UIColor(red: 0.95, green: 0.42, blue: 0.42, alpha: 1),           // bright red
        UIColor(red: 0.44, green: 0.89, blue: 0.49, alpha: 1),           // bright green
        UIColor(red: 0.96, green: 0.80, blue: 0.42, alpha: 1),           // bright yellow
        UIColor(red: 0.50, green: 0.62, blue: 0.96, alpha: 1),           // bright blue
        UIColor(red: 0.78, green: 0.50, blue: 0.91, alpha: 1),           // bright magenta
        UIColor(red: 0.44, green: 0.86, blue: 0.86, alpha: 1),           // bright cyan
        UIColor(red: 1.0, green: 1.0, blue: 1.0, alpha: 1),              // bright white
    ]

    private static func paletteColor(_ entry: Int) -> UIColor {
        switch entry {
        case 0...15:
            return standardPalette[entry]
        case 16...231:
            let index = entry - 16
            let step: (Int) -> CGFloat = { level in CGFloat(level) / 5 }
            return UIColor(
                red: step(index / 36),
                green: step((index % 36) / 6),
                blue: step(index % 6),
                alpha: 1
            )
        default:
            let level = min(max(entry - 232, 0), 23)
            let gray = CGFloat(level) / 23 * 0.85 + 0.08
            return UIColor(white: gray, alpha: 1)
        }
    }

    /// One run as an attributed string.
    static func attributed(
        run: ANSITextRun, font: UIFont, defaultColor: UIColor
    ) -> NSAttributedString {
        var attributes: [NSAttributedString.Key: Any] = [.font: font]
        var foreground = run.style.foreground.map(color) ?? defaultColor
        var background = run.style.background.map(color)
        if run.style.reverse {
            let swapped = foreground
            foreground = background ?? defaultSurface
            background = swapped
        }
        attributes[.foregroundColor] = foreground
        if let background {
            attributes[.backgroundColor] = background
        }
        if run.style.bold, let descriptor = font.fontDescriptor.withSymbolicTraits(.traitBold) {
            attributes[.font] = UIFont(descriptor: descriptor, size: font.pointSize)
        }
        if run.style.italic, let descriptor = font.fontDescriptor.withSymbolicTraits(.traitItalic) {
            attributes[.font] = UIFont(descriptor: descriptor, size: font.pointSize)
        }
        if run.style.underline {
            attributes[.underlineStyle] = NSUnderlineStyle.single.rawValue
        }
        if run.style.strikethrough {
            attributes[.strikethroughStyle] = NSUnderlineStyle.single.rawValue
        }
        return NSAttributedString(string: run.text, attributes: attributes)
    }

    /// The reversed-video fallback when no background was set: the output
    /// surface's own color.
    static let defaultSurface = UIColor(white: 0.07, alpha: 1)
}
