import SwiftUI

/// Native Conductor mark at the 20, 32, and 60 pt optical sizes used by the
/// Campus boards. The baton uses the brand accent while the conductor and
/// canopy use the theme's primary mark color.
struct ConductorMark: View {
    var size: CGFloat = 20

    @Environment(\.skinPalette) private var palette

    var body: some View {
        mark(bodyColor: palette.color(.fieldText), batonColor: palette.color(.brandAccent))
            .accessibilityHidden(true)
    }

    private func mark(bodyColor: Color, batonColor: Color) -> some View {
        ZStack {
            Circle().fill(bodyColor).frame(width: 1.4, height: 1.4)
                .position(x: 5.91, y: 4.08)
            Circle().fill(bodyColor).frame(width: 1.4, height: 1.4)
                .position(x: 7.23, y: 3.24)
            Circle().fill(bodyColor).frame(width: 1.4, height: 1.4)
                .position(x: 8.88, y: 2.81)
            Circle().fill(bodyColor).frame(width: 1.4, height: 1.4)
                .position(x: 10.59, y: 3.23)
            Circle().fill(bodyColor).frame(width: 1.4, height: 1.4)
                .position(x: 11.86, y: 4.11)
            Circle().stroke(bodyColor, lineWidth: 1.2).frame(width: 0.8, height: 0.8)
                .position(x: 8.62, y: 9.56)
            Slash().stroke(batonColor, style: StrokeStyle(lineWidth: 1.2, lineCap: .round))
            VerticalTick().stroke(bodyColor, style: StrokeStyle(lineWidth: 1.2, lineCap: .round))
            CrownArc().fill(bodyColor)
            FigureOutline().stroke(bodyColor, style: StrokeStyle(lineWidth: 1.2, lineCap: .round, lineJoin: .round))
            FaintHairline1().stroke(bodyColor.opacity(0.12), style: StrokeStyle(lineWidth: 1.2, lineCap: .round))
            FaintHairline2().stroke(bodyColor.opacity(0.12), style: StrokeStyle(lineWidth: 1.2, lineCap: .round))
        }
        .frame(width: 17, height: 17)
        .scaleEffect(size / 17)
        .frame(width: size, height: size)
    }
}

/// Horizontal brand lockup used by connection and settings screens.
struct ConductorIdentity: View {
    var markSize: CGFloat = 32
    var labelSize: CGFloat?
    var spacing: CGFloat?

    @Environment(\.skinPalette) private var palette

    var body: some View {
        HStack(spacing: spacing ?? max(10, markSize * 0.45)) {
            ConductorMark(size: markSize)
            Text("Conductor")
                .font(NativeFont.body(labelSize ?? markSize * 0.75, weight: .semibold))
                .foregroundStyle(palette.color(.primaryText))
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Conductor")
    }
}


/// The wand slash beside the figure's raised hand.
private struct Slash: Shape {
    func path(in rect: CGRect) -> Path {
        var path = Path()
        path.move(to: CGPoint(x: 10.58, y: 7.26))
        path.addLine(to: CGPoint(x: 11.78, y: 6.06))
        return path
    }
}

/// The staff under the figure.
private struct VerticalTick: Shape {
    func path(in rect: CGRect) -> Path {
        var path = Path()
        path.move(to: CGPoint(x: 9.09, y: 10.85))
        path.addLine(to: CGPoint(x: 9.09, y: 13.9))
        return path
    }
}

/// First faint detail stroke (web opacity 0.12).
private struct FaintHairline1: Shape {
    func path(in rect: CGRect) -> Path {
        var path = Path()
        path.move(to: CGPoint(x: 9.11, y: 8.9))
        path.addLine(to: CGPoint(x: 7.91, y: 10.1))
        return path
    }
}

/// Second faint detail stroke (web opacity 0.12).
private struct FaintHairline2: Shape {
    func path(in rect: CGRect) -> Path {
        var path = Path()
        path.move(to: CGPoint(x: 9.33, y: 10.05))
        path.addLine(to: CGPoint(x: 8.13, y: 11))
        return path
    }
}

/// The crown arc above the figure (filled path).
private struct CrownArc: Shape {
    func path(in rect: CGRect) -> Path {
        var path = Path()
        path.move(to: CGPoint(x: 6.618, y: 3.867))
        path.addCurve(to: CGPoint(x: 8.488, y: 3.26), control1: CGPoint(x: 7.087, y: 3.508), control2: CGPoint(x: 7.774, y: 3.26))
        path.addCurve(to: CGPoint(x: 11.33, y: 5.881), control1: CGPoint(x: 10.303, y: 3.26), control2: CGPoint(x: 11.33, y: 4.545))
        path.addCurve(to: CGPoint(x: 11.243, y: 5.887), control1: CGPoint(x: 11.33, y: 5.921), control2: CGPoint(x: 11.258, y: 5.917))
        path.addCurve(to: CGPoint(x: 7.631, y: 3.891), control1: CGPoint(x: 10.55, y: 4.577), control2: CGPoint(x: 9.183, y: 3.865))
        path.addCurve(to: CGPoint(x: 7.619, y: 3.844), control1: CGPoint(x: 7.576, y: 3.891), control2: CGPoint(x: 7.58, y: 3.852))
        path.addCurve(to: CGPoint(x: 11.2, y: 5.649), control1: CGPoint(x: 9.049, y: 3.623), control2: CGPoint(x: 10.603, y: 4.422))
        path.addCurve(to: CGPoint(x: 8.488, y: 3.413), control1: CGPoint(x: 10.981, y: 4.281), control2: CGPoint(x: 9.902, y: 3.413))
        path.addCurve(to: CGPoint(x: 6.656, y: 3.889), control1: CGPoint(x: 7.81, y: 3.413), control2: CGPoint(x: 7.166, y: 3.636))
        path.addCurve(to: CGPoint(x: 6.618, y: 3.867), control1: CGPoint(x: 6.618, y: 3.903), control2: CGPoint(x: 6.598, y: 3.884))
        return path
    }
}

/// The figure outline (stroked path, round caps and joins).
private struct FigureOutline: Shape {
    func path(in rect: CGRect) -> Path {
        var path = Path()
        path.move(to: CGPoint(x: 8.17, y: 13.914))
        path.addLine(to: CGPoint(x: 7.923, y: 11.883))
        path.addLine(to: CGPoint(x: 7.566, y: 11.017))
        path.addLine(to: CGPoint(x: 7.863, y: 9.903))
        path.addLine(to: CGPoint(x: 7.78, y: 9.196))
        path.addCurve(to: CGPoint(x: 7.025, y: 9.559), control1: CGPoint(x: 7.529, y: 9.317), control2: CGPoint(x: 7.23, y: 9.559))
        path.addCurve(to: CGPoint(x: 6.111, y: 9.064), control1: CGPoint(x: 6.821, y: 9.559), control2: CGPoint(x: 6.283, y: 9.217))
        path.addCurve(to: CGPoint(x: 6.315, y: 8.752), control1: CGPoint(x: 5.936, y: 8.894), control2: CGPoint(x: 6.115, y: 8.667))
        path.addCurve(to: CGPoint(x: 6.97, y: 9.062), control1: CGPoint(x: 6.523, y: 8.884), control2: CGPoint(x: 6.853, y: 9.062))
        path.addCurve(to: CGPoint(x: 7.927, y: 8.302), control1: CGPoint(x: 7.149, y: 9.024), control2: CGPoint(x: 7.563, y: 8.385))
        path.addCurve(to: CGPoint(x: 8.28, y: 8.376), control1: CGPoint(x: 8.076, y: 8.281), control2: CGPoint(x: 8.231, y: 8.304))
        path.addLine(to: CGPoint(x: 8.497, y: 8.816))
        path.addLine(to: CGPoint(x: 8.746, y: 8.374))
        path.addCurve(to: CGPoint(x: 9.095, y: 8.236), control1: CGPoint(x: 8.814, y: 8.278), control2: CGPoint(x: 8.991, y: 8.249))
        path.addCurve(to: CGPoint(x: 9.914, y: 7.977), control1: CGPoint(x: 9.412, y: 8.2), control2: CGPoint(x: 9.771, y: 8.13))
        path.addCurve(to: CGPoint(x: 10.316, y: 7.284), control1: CGPoint(x: 10.069, y: 7.79), control2: CGPoint(x: 10.222, y: 7.433))
        path.addCurve(to: CGPoint(x: 10.639, y: 7.484), control1: CGPoint(x: 10.439, y: 7.136), control2: CGPoint(x: 10.707, y: 7.263))
        path.addCurve(to: CGPoint(x: 10.171, y: 8.427), control1: CGPoint(x: 10.537, y: 7.775), control2: CGPoint(x: 10.309, y: 8.266))
        path.addCurve(to: CGPoint(x: 9.25, y: 8.992), control1: CGPoint(x: 9.935, y: 8.642), control2: CGPoint(x: 9.439, y: 8.884))
        path.addLine(to: CGPoint(x: 9.142, y: 9.897))
        path.addLine(to: CGPoint(x: 9.439, y: 11.025))
        path.addLine(to: CGPoint(x: 9.112, y: 11.826))
        path.addLine(to: CGPoint(x: 8.848, y: 13.914))
        path.addLine(to: CGPoint(x: 10.105, y: 13.914))
        path.addCurve(to: CGPoint(x: 10.22, y: 14.018), control1: CGPoint(x: 10.169, y: 13.914), control2: CGPoint(x: 10.22, y: 13.959))
        path.addLine(to: CGPoint(x: 10.22, y: 14.46))
        path.addCurve(to: CGPoint(x: 10.118, y: 14.56), control1: CGPoint(x: 10.22, y: 14.518), control2: CGPoint(x: 10.178, y: 14.56))
        path.addLine(to: CGPoint(x: 6.87, y: 14.56))
        path.addCurve(to: CGPoint(x: 6.772, y: 14.46), control1: CGPoint(x: 6.811, y: 14.56), control2: CGPoint(x: 6.772, y: 14.518))
        path.addLine(to: CGPoint(x: 6.772, y: 14.018))
        path.addCurve(to: CGPoint(x: 6.883, y: 13.914), control1: CGPoint(x: 6.772, y: 13.959), control2: CGPoint(x: 6.823, y: 13.914))
        path.addLine(to: CGPoint(x: 8.17, y: 13.914))
        return path
    }
}
