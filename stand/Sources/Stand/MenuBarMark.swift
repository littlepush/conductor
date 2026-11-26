import AppKit
import SwiftUI


///




enum MenuBarMark {

    private static var cache: [StandStatus: NSImage] = [:]

    private static var plainCache: NSImage?


    static func plainImage() -> NSImage {
        if let plainCache { return plainCache }
        let image = makeTemplateImage { mark in
            mark.draw(in: markRect)
        }
        plainCache = image
        return image
    }


    static func statusImage(for status: StandStatus) -> NSImage {
        if let cached = cache[status] { return cached }
        let image = makeTemplateImage { mark in
            mark.draw(in: markRect, from: .zero, operation: .sourceOver, fraction: markOpacity(status))
            switch badge(for: status) {
            case .none:
                break
            case .dot:
                drawDotBadge()
            case .exclamation:
                drawExclamationBadge()
            }
        }
        cache[status] = image
        return image
    }



    private static let markRect = NSRect(x: 0, y: 0, width: 18, height: 18)



    static func markOpacity(_ status: StandStatus) -> CGFloat {
        switch status {
        case .running, .waitingHuman, .observing:
            return 1.0
        case .starting, .error:
            return 0.45
        case .stopped:
            return 0.30
        }
    }


    enum Badge {
        case none

        case dot

        case exclamation
    }

    static func badge(for status: StandStatus) -> Badge {
        switch status {
        case .waitingHuman:
            return .dot
        case .error:
            return .exclamation
        case .stopped, .starting, .running, .observing:
            return .none
        }
    }




    private static func makeTemplateImage(_ draw: (NSImage) -> Void) -> NSImage {
        let image = NSImage(size: markRect.size)
        image.lockFocus()
        draw(loadMark())
        image.unlockFocus()
        image.isTemplate = true
        return image
    }



    private static func loadMark() -> NSImage {
        guard let url = Bundle.module.url(forResource: "MenuBarMark", withExtension: "pdf") else {
            fatalError("MenuBarMark.pdf is missing from the bundle: check the resources declaration in Package.swift and the Stand_Stand.bundle copy step in build-app.sh")
        }
        guard let image = NSImage(contentsOf: url) else {
            fatalError("MenuBarMark.pdf cannot be read: the icon asset is corrupt, rerun stand/scripts/make-icons.sh to regenerate it")
        }
        return image
    }


    private static func drawDotBadge() {
        let path = NSBezierPath(
            ovalIn: NSRect(x: 18 - 2.4 - 2.0, y: 18 - 2.4 - 2.0, width: 4.0, height: 4.0)
        )
        NSColor.black.setFill()
        path.fill()
    }



    private static func drawExclamationBadge() {
        let badge = NSBezierPath()
        badge.appendOval(in: NSRect(x: 18 - 3.4 - 3.4, y: 18 - 3.4 - 3.4, width: 6.8, height: 6.8))
        let bar = NSBezierPath(roundedRect: NSRect(x: 18 - 3.4 - 0.5, y: 18 - 3.4 + 0.6, width: 1.0, height: 2.4), xRadius: 0.5, yRadius: 0.5)
        badge.append(bar)
        badge.appendOval(in: NSRect(x: 18 - 3.4 - 0.65, y: 18 - 3.4 - 1.3, width: 1.3, height: 1.3))
        badge.windingRule = .evenOdd
        NSColor.black.setFill()
        badge.fill()
    }
}



extension MenuBarMark {

    static func labelImage(for status: StandStatus) -> Image {
        Image(nsImage: statusImage(for: status))
    }
}
