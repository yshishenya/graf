import AppKit
import SwiftUI
import TwoBrainRecShared

/// Чистая математика кадров для векторной схемы выдачи разрешений macOS.
/// Используется в `DesktopPermissionVisualGuideView` и покрыта модульными тестами.
public struct PermissionVisualGuideFrame: Equatable, Sendable {
    public let iconOffset: CGSize
    public let iconScale: CGFloat
    public let iconOpacity: Double
    public let cursorOffset: CGSize
    public let cursorScale: CGFloat
    public let cursorOpacity: Double
    public let targetHighlight: Double
    public let droppedRowOpacity: Double
    public let droppedRowOffsetY: CGFloat
    public let toggleProgress: Double
    public let dashPhase: CGFloat

    public static func systemAudio(
        phase rawPhase: Double,
        reduceMotion: Bool
    ) -> PermissionVisualGuideFrame {
        if reduceMotion {
            return PermissionVisualGuideFrame(
                iconOffset: .zero,
                iconScale: 1.0,
                iconOpacity: 0.92,
                cursorOffset: CGSize(width: 178, height: 2),
                cursorScale: 1.0,
                cursorOpacity: 0.0,
                targetHighlight: 0.85,
                droppedRowOpacity: 1.0,
                droppedRowOffsetY: 0,
                toggleProgress: 1.0,
                dashPhase: 0
            )
        }

        let safePhase = rawPhase.isFinite ? rawPhase : 0.0
        let p = safePhase - floor(safePhase)
        let dashPhase = CGFloat(p * 64.0)

        // 1. Положение иконки GRAF (из левого слота в центр верхнего списка окна настроек)
        let dropX: CGFloat = 158
        let dropY: CGFloat = 12
        let iconX: CGFloat
        let iconY: CGFloat
        let iconScale: CGFloat
        let iconOpacity: Double
        if p < 0.14 {
            iconX = 0; iconY = 0; iconScale = 1.0; iconOpacity = 1.0
        } else if p < 0.20 {
            let t = easeInOut((p - 0.14) / 0.06)
            iconX = 0
            iconY = -2 * t
            iconScale = 1.0 - 0.08 * t
            iconOpacity = 1.0
        } else if p < 0.52 {
            let t = easeInOut((p - 0.20) / 0.32)
            iconX = dropX * t
            iconY = -2 + (dropY + 2) * t - 16 * sin(t * .pi)
            iconScale = 0.92 - 0.06 * t
            iconOpacity = 1.0
        } else if p < 0.58 {
            let t = easeInOut((p - 0.52) / 0.06)
            iconX = dropX
            iconY = dropY
            iconScale = 0.86 - 0.11 * t
            iconOpacity = 1.0 - t
        } else if p < 0.94 {
            iconX = 0; iconY = 0; iconScale = 1.0; iconOpacity = 0.0
        } else {
            let t = (p - 0.94) / 0.06
            iconX = 0; iconY = 0; iconScale = 1.0; iconOpacity = t
        }

        // 2. Положение курсора: берет иконку -> бросает в верхний список -> нажимает тумблер (234.5, 74)
        let toggleX: CGFloat = 197.5
        let toggleY: CGFloat = 11.0
        let cursorX: CGFloat
        let cursorY: CGFloat
        let cursorScale: CGFloat
        let cursorOpacity: Double
        if p < 0.10 {
            let t = easeInOut(p / 0.10)
            cursorX = 8 * (1 - t)
            cursorY = 14 * (1 - t)
            cursorScale = 1.0
            cursorOpacity = t
        } else if p < 0.20 {
            let t = easeInOut((p - 0.10) / 0.10)
            cursorX = 0
            cursorY = -2 * t
            cursorScale = 1.0 - 0.08 * t
            cursorOpacity = 1.0
        } else if p < 0.52 {
            let t = easeInOut((p - 0.20) / 0.32)
            cursorX = dropX * t
            cursorY = -2 + (dropY + 2) * t - 16 * sin(t * .pi)
            cursorScale = 0.92
            cursorOpacity = 1.0
        } else if p < 0.58 {
            let t = easeInOut((p - 0.52) / 0.06)
            cursorX = dropX
            cursorY = dropY
            cursorScale = 0.92 + 0.08 * t
            cursorOpacity = 1.0
        } else if p < 0.72 {
            let t = easeInOut((p - 0.58) / 0.14)
            cursorX = dropX + (toggleX - dropX) * t
            cursorY = dropY + (toggleY - dropY) * t
            cursorScale = 1.0
            cursorOpacity = 1.0
        } else if p < 0.77 {
            let t = easeInOut((p - 0.72) / 0.05)
            cursorX = toggleX
            cursorY = toggleY
            cursorScale = 1.0 - 0.14 * t
            cursorOpacity = 1.0
        } else if p < 0.84 {
            let t = easeInOut((p - 0.77) / 0.07)
            cursorX = toggleX
            cursorY = toggleY
            cursorScale = 0.86 + 0.14 * t
            cursorOpacity = 1.0
        } else if p < 0.94 {
            cursorX = toggleX; cursorY = toggleY; cursorScale = 1.0; cursorOpacity = 1.0
        } else {
            let t = (p - 0.94) / 0.06
            cursorX = toggleX; cursorY = toggleY; cursorScale = 1.0; cursorOpacity = 1.0 - t
        }

        // 3. Подсветка верхнего списка при подлете иконки
        let targetHighlight: Double
        if p < 0.34 {
            targetHighlight = 0.0
        } else if p < 0.46 {
            targetHighlight = easeInOut((p - 0.34) / 0.12)
        } else if p < 0.60 {
            targetHighlight = 1.0
        } else if p < 0.68 {
            targetHighlight = 1.0 - easeInOut((p - 0.60) / 0.08)
        } else {
            targetHighlight = 0.0
        }

        // 4. Появление строки GRAF в верхнем списке
        let droppedRowOpacity: Double
        let droppedRowOffsetY: CGFloat
        if p < 0.54 {
            droppedRowOpacity = 0.0; droppedRowOffsetY = -3
        } else if p < 0.62 {
            let t = easeInOut((p - 0.54) / 0.08)
            droppedRowOpacity = t
            droppedRowOffsetY = -3 * (1 - t)
        } else if p < 0.94 {
            droppedRowOpacity = 1.0; droppedRowOffsetY = 0
        } else {
            let t = (p - 0.94) / 0.06
            droppedRowOpacity = 1.0 - t
            droppedRowOffsetY = 0
        }

        // 5. Переключение тумблера в положение Вкл
        let toggleProgress: Double
        if p < 0.74 {
            toggleProgress = 0.0
        } else if p < 0.79 {
            toggleProgress = easeInOut((p - 0.74) / 0.05)
        } else if p < 0.94 {
            toggleProgress = 1.0
        } else {
            toggleProgress = 1.0 - (p - 0.94) / 0.06
        }

        return PermissionVisualGuideFrame(
            iconOffset: CGSize(width: iconX, height: iconY),
            iconScale: iconScale,
            iconOpacity: iconOpacity,
            cursorOffset: CGSize(width: cursorX, height: cursorY),
            cursorScale: cursorScale,
            cursorOpacity: cursorOpacity,
            targetHighlight: targetHighlight,
            droppedRowOpacity: droppedRowOpacity,
            droppedRowOffsetY: droppedRowOffsetY,
            toggleProgress: toggleProgress,
            dashPhase: dashPhase
        )
    }

    public static func microphone(
        phase rawPhase: Double,
        reduceMotion: Bool
    ) -> PermissionVisualGuideFrame {
        if reduceMotion {
            return PermissionVisualGuideFrame(
                iconOffset: .zero,
                iconScale: 1.0,
                iconOpacity: 1.0,
                cursorOffset: .zero,
                cursorScale: 1.0,
                cursorOpacity: 0.0,
                targetHighlight: 1.0,
                droppedRowOpacity: 1.0,
                droppedRowOffsetY: 0,
                toggleProgress: 1.0,
                dashPhase: 0
            )
        }

        let safePhase = rawPhase.isFinite ? rawPhase : 0.0
        let p = safePhase - floor(safePhase)

        let cursorX: CGFloat
        let cursorY: CGFloat
        let cursorScale: CGFloat
        let cursorOpacity: Double
        if p < 0.16 {
            let t = easeInOut(p / 0.16)
            cursorX = -24 * (1 - t)
            cursorY = 16 * (1 - t)
            cursorScale = 1.0
            cursorOpacity = t
        } else if p < 0.36 {
            cursorX = 0; cursorY = 0; cursorScale = 1.0; cursorOpacity = 1.0
        } else if p < 0.42 {
            let t = easeInOut((p - 0.36) / 0.06)
            cursorX = 0; cursorY = 0; cursorScale = 1.0 - 0.14 * t; cursorOpacity = 1.0
        } else if p < 0.50 {
            let t = easeInOut((p - 0.42) / 0.08)
            cursorX = 0; cursorY = 0; cursorScale = 0.86 + 0.14 * t; cursorOpacity = 1.0
        } else if p < 0.90 {
            cursorX = 0; cursorY = 0; cursorScale = 1.0; cursorOpacity = 1.0
        } else {
            let t = (p - 0.90) / 0.10
            cursorX = 0; cursorY = 0; cursorScale = 1.0; cursorOpacity = 1.0 - t
        }

        let toggleProgress: Double
        if p < 0.38 {
            toggleProgress = 0.0
        } else if p < 0.45 {
            toggleProgress = easeInOut((p - 0.38) / 0.07)
        } else if p < 0.92 {
            toggleProgress = 1.0
        } else {
            toggleProgress = 1.0 - (p - 0.92) / 0.08
        }

        return PermissionVisualGuideFrame(
            iconOffset: .zero,
            iconScale: 1.0,
            iconOpacity: 1.0,
            cursorOffset: CGSize(width: cursorX, height: cursorY),
            cursorScale: cursorScale,
            cursorOpacity: cursorOpacity,
            targetHighlight: 1.0,
            droppedRowOpacity: 1.0,
            droppedRowOffsetY: 0,
            toggleProgress: toggleProgress,
            dashPhase: 0
        )
    }

    private static func easeInOut(_ x: Double) -> Double {
        let clamped = max(0, min(1, x))
        return clamped * clamped * (3 - 2 * clamped)
    }
}

/// Наглядная векторная анимированная схема выдачи прав macOS («откуда и куда перетаскивать»).
/// Автоматически адаптируется под светлую/темную тему macOS и уважает системную настройку Reduce Motion.
public struct DesktopPermissionVisualGuideView: View {
    public static let systemAudioCycleSeconds: Double = 4.2
    public static let microphoneCycleSeconds: Double = 3.0

    public let step: DesktopPermissionStep
    public let applicationName: String
    public let sourceLabel: String

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.colorScheme) private var colorScheme
    @ObservedObject private var localeObserver = GrafLocaleObserver.shared
    @State private var animationStartDate = Date()

    public init(
        step: DesktopPermissionStep,
        applicationName: String,
        sourceLabel: String? = nil
    ) {
        self.step = step
        self.applicationName = applicationName
        self.sourceLabel = sourceLabel ?? GrafL10n.tr("onboarding.visualGuide.fromHere")
    }

    public var body: some View {
        let _ = localeObserver.locale
        Group {
            if reduceMotion {
                renderedScene(at: animationStartDate)
            } else {
                TimelineView(.animation(minimumInterval: 1.0 / 30.0)) { timeline in
                    renderedScene(at: timeline.date)
                }
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 9)
        .frame(maxWidth: .infinity)
        .background(DesktopDesignTokens.surface2, in: RoundedRectangle(cornerRadius: 11, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 11, style: .continuous)
                .stroke(DesktopDesignTokens.lineSoft, lineWidth: 1)
        )
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(accessibilityDescription)
        .onChange(of: step) { _, _ in
            animationStartDate = Date()
        }
    }

    private var accessibilityDescription: String {
        switch step {
        case .systemAudio:
            return GrafL10n.format("onboarding.visualGuide.a11ySystemAudio", ["app": applicationName])
        case .microphone:
            return GrafL10n.format("onboarding.visualGuide.a11yMicrophone", ["app": applicationName])
        }
    }

    @ViewBuilder
    private func renderedScene(at date: Date) -> some View {
        let elapsed = max(0, date.timeIntervalSince(animationStartDate))
        switch step {
        case .systemAudio:
            let phase = (elapsed / Self.systemAudioCycleSeconds)
                .truncatingRemainder(dividingBy: 1.0)
            let frame = PermissionVisualGuideFrame.systemAudio(phase: phase, reduceMotion: reduceMotion)
            SystemAudioDragDiagram(
                applicationName: applicationName,
                sourceLabel: sourceLabel,
                frame: frame,
                isDark: colorScheme == .dark
            )
            .aspectRatio(264.0 / 126.0, contentMode: .fit)
        case .microphone:
            let phase = (elapsed / Self.microphoneCycleSeconds)
                .truncatingRemainder(dividingBy: 1.0)
            let frame = PermissionVisualGuideFrame.microphone(phase: phase, reduceMotion: reduceMotion)
            MicrophoneToggleDiagram(
                applicationName: applicationName,
                frame: frame,
                isDark: colorScheme == .dark
            )
            .aspectRatio(264.0 / 114.0, contentMode: .fit)
        }
    }
}

// MARK: - System Audio (Drag into Upper List + Toggle ON)

private struct SystemAudioDragDiagram: View {
    let applicationName: String
    let sourceLabel: String
    let frame: PermissionVisualGuideFrame
    let isDark: Bool

    var body: some View {
        GeometryReader { geo in
            if geo.size.width > 1, geo.size.height > 1 {
                let rawScale = min(geo.size.width / 264.0, geo.size.height / 126.0)
                let scale = rawScale.isFinite && rawScale > 0 ? rawScale : 1.0
                let xOffset = (geo.size.width - 264.0 * scale) / 2
                let yOffset = (geo.size.height - 126.0 * scale) / 2

                ZStack(alignment: .topLeading) {
                    // Подписи сверху
                    Text(sourceLabel)
                        .font(.system(size: 8.5, weight: .semibold))
                        .foregroundStyle(DesktopDesignTokens.muted)
                        .lineLimit(1)
                        .minimumScaleFactor(0.75)
                        .frame(width: 66, alignment: .center)
                        .offset(x: 1, y: 1)

                    Text(GrafL10n.tr("onboarding.visualGuide.systemSettingsWindow"))
                        .font(.system(size: 8.5, weight: .semibold))
                        .foregroundStyle(DesktopDesignTokens.text.opacity(0.76))
                        .lineLimit(1)
                        .minimumScaleFactor(0.8)
                        .frame(width: 146, alignment: .center)
                        .offset(x: 114, y: 1)

                    // Левый источник ("Отсюда")
                    RoundedRectangle(cornerRadius: 9, style: .continuous)
                        .fill(DesktopDesignTokens.text.opacity(isDark ? 0.04 : 0.035))
                        .overlay(
                            RoundedRectangle(cornerRadius: 9, style: .continuous)
                                .stroke(DesktopDesignTokens.text.opacity(0.14), lineWidth: 1)
                        )
                        .frame(width: 56, height: 86)
                        .offset(x: 6, y: 20)

                    // Пунктирный слот старта иконки GRAF
                    RoundedRectangle(cornerRadius: 8, style: .continuous)
                        .stroke(
                            DesktopDesignTokens.accent.opacity(0.42),
                            style: StrokeStyle(lineWidth: 1.1, dash: [3, 2.5])
                        )
                        .frame(width: 32, height: 32)
                        .offset(x: 18, y: 44)

                    // Изогнутая пунктирная стрелка с анимацией потока
                    CurvedFlowArrow(dashPhase: frame.dashPhase)
                        .frame(width: 264, height: 126)

                    // Правое мини-окно «Системные настройки»
                    miniSettingsWindow

                    // Летящая иконка GRAF
                    MiniGrafAppBadge(size: 32, cornerRadius: 8)
                        .scaleEffect(frame.iconScale)
                        .opacity(frame.iconOpacity)
                        .offset(
                            x: 18 + frame.iconOffset.width,
                            y: 44 + frame.iconOffset.height
                        )

                    // Курсор macOS
                    MacPointerArrow()
                        .frame(width: 14, height: 18)
                        .scaleEffect(frame.cursorScale, anchor: .topLeading)
                        .opacity(frame.cursorOpacity)
                        .offset(
                            x: 36 + frame.cursorOffset.width,
                            y: 62 + frame.cursorOffset.height
                        )
                }
                .frame(width: 264, height: 126, alignment: .topLeading)
                .scaleEffect(scale, anchor: .topLeading)
                .offset(x: xOffset, y: yOffset)
            }
        }
    }

    private var miniSettingsWindow: some View {
        ZStack(alignment: .topLeading) {
            // Корпус окна
            RoundedRectangle(cornerRadius: 9, style: .continuous)
                .fill(DesktopDesignTokens.text.opacity(isDark ? 0.055 : 0.04))
                .overlay(
                    RoundedRectangle(cornerRadius: 9, style: .continuous)
                        .stroke(DesktopDesignTokens.text.opacity(0.22), lineWidth: 1)
                )
                .frame(width: 142, height: 96)
                .offset(x: 116, y: 20)

            // Разделитель заголовка
            Rectangle()
                .fill(DesktopDesignTokens.text.opacity(0.12))
                .frame(width: 142, height: 0.8)
                .offset(x: 116, y: 34)

            // Три светофора macOS
            HStack(spacing: 3) {
                Circle().fill(Color(red: 1.0, green: 0.37, blue: 0.34)).frame(width: 4.5, height: 4.5)
                Circle().fill(Color(red: 1.0, green: 0.74, blue: 0.18)).frame(width: 4.5, height: 4.5)
                Circle().fill(Color(red: 0.16, green: 0.78, blue: 0.25)).frame(width: 4.5, height: 4.5)
            }
            .offset(x: 122, y: 24.8)

            // Вертикальный разделитель сайдбара
            Rectangle()
                .fill(DesktopDesignTokens.text.opacity(0.10))
                .frame(width: 0.8, height: 82)
                .offset(x: 146, y: 34)

            // Пункты сайдбара (активный пункт подсвечен синим, как в macOS)
            RoundedRectangle(cornerRadius: 2)
                .fill(DesktopDesignTokens.text.opacity(0.16))
                .frame(width: 20, height: 4)
                .offset(x: 121, y: 42)
            RoundedRectangle(cornerRadius: 2.5)
                .fill(Color(red: 0.20, green: 0.47, blue: 0.96).opacity(0.88))
                .frame(width: 20, height: 5)
                .offset(x: 121, y: 50)
            RoundedRectangle(cornerRadius: 2)
                .fill(DesktopDesignTokens.text.opacity(0.14))
                .frame(width: 16, height: 4)
                .offset(x: 121, y: 59)

            // Верхний целевой блок: «Запись экрана и звука»
            Text(GrafL10n.tr("onboarding.visualGuide.screenAndAudioList"))
                .font(.system(size: 7.2, weight: .semibold))
                .foregroundStyle(DesktopDesignTokens.text.opacity(0.84))
                .lineLimit(1)
                .minimumScaleFactor(0.8)
                .frame(width: 102, alignment: .leading)
                .offset(x: 152, y: 37)

            RoundedRectangle(cornerRadius: 6, style: .continuous)
                .fill(DesktopDesignTokens.accentSolid.opacity(0.03 + 0.14 * frame.targetHighlight))
                .overlay(
                    RoundedRectangle(cornerRadius: 6, style: .continuous)
                        .stroke(
                            DesktopDesignTokens.accent.opacity(0.38 + 0.62 * frame.targetHighlight),
                            style: StrokeStyle(lineWidth: 1.25, dash: [3.5, 2.5])
                        )
                )
                .frame(width: 101, height: 39)
                .offset(x: 151, y: 48)

            // Существующая нейтральная строка в верхнем списке
            Circle()
                .fill(DesktopDesignTokens.text.opacity(0.22))
                .frame(width: 7, height: 7)
                .offset(x: 156, y: 53.5)
            RoundedRectangle(cornerRadius: 2)
                .fill(DesktopDesignTokens.text.opacity(0.22))
                .frame(width: 38, height: 3.8)
                .offset(x: 166, y: 55.2)
            Capsule()
                .fill(DesktopDesignTokens.text.opacity(0.18))
                .frame(width: 15, height: 7)
                .offset(x: 231, y: 53.5)

            // Появляющаяся строка GRAF + анимированный тумблер
            HStack(spacing: 4) {
                MiniGrafAppBadge(size: 12, cornerRadius: 3.5)
                Text(applicationName)
                    .font(.system(size: 7.8, weight: .semibold))
                    .foregroundStyle(DesktopDesignTokens.text)
                    .lineLimit(1)
                Spacer(minLength: 2)
                MiniAnimatedToggle(progress: frame.toggleProgress, width: 21, height: 10.5)
            }
            .padding(.horizontal, 4)
            .frame(width: 95, height: 18)
            .background(
                DesktopDesignTokens.accentSolid.opacity(0.16),
                in: RoundedRectangle(cornerRadius: 4.5, style: .continuous)
            )
            .opacity(frame.droppedRowOpacity)
            .offset(x: 154, y: 65 + frame.droppedRowOffsetY)

            // Нижний приглушенный блок («Только звук» — не целевой)
            RoundedRectangle(cornerRadius: 4, style: .continuous)
                .fill(DesktopDesignTokens.text.opacity(0.03))
                .overlay(
                    RoundedRectangle(cornerRadius: 4, style: .continuous)
                        .stroke(DesktopDesignTokens.text.opacity(0.09), lineWidth: 0.8)
                )
                .frame(width: 101, height: 15)
                .offset(x: 151, y: 94)

            RoundedRectangle(cornerRadius: 1.5)
                .fill(DesktopDesignTokens.text.opacity(0.14))
                .frame(width: 44, height: 3)
                .offset(x: 157, y: 100)
        }
    }
}

// MARK: - Microphone (Toggle Only — No Drag)

private struct MicrophoneToggleDiagram: View {
    let applicationName: String
    let frame: PermissionVisualGuideFrame
    let isDark: Bool

    var body: some View {
        GeometryReader { geo in
            if geo.size.width > 1, geo.size.height > 1 {
                let rawScale = min(geo.size.width / 264.0, geo.size.height / 114.0)
                let scale = rawScale.isFinite && rawScale > 0 ? rawScale : 1.0
                let xOffset = (geo.size.width - 264.0 * scale) / 2
                let yOffset = (geo.size.height - 114.0 * scale) / 2

                ZStack(alignment: .topLeading) {
                    Text(GrafL10n.tr("onboarding.visualGuide.micSettingsPath"))
                        .font(.system(size: 8.8, weight: .semibold))
                        .foregroundStyle(DesktopDesignTokens.text.opacity(0.74))
                        .lineLimit(1)
                        .minimumScaleFactor(0.8)
                        .frame(width: 264, alignment: .center)
                        .offset(x: 0, y: 2)

                    // Одно мини-окно настроек
                    RoundedRectangle(cornerRadius: 9, style: .continuous)
                        .fill(DesktopDesignTokens.text.opacity(isDark ? 0.055 : 0.04))
                        .overlay(
                            RoundedRectangle(cornerRadius: 9, style: .continuous)
                                .stroke(DesktopDesignTokens.text.opacity(0.22), lineWidth: 1)
                        )
                        .frame(width: 212, height: 86)
                        .offset(x: 26, y: 20)

                    Rectangle()
                        .fill(DesktopDesignTokens.text.opacity(0.12))
                        .frame(width: 212, height: 0.8)
                        .offset(x: 26, y: 34)

                    HStack(spacing: 3.5) {
                        Circle().fill(Color(red: 1.0, green: 0.37, blue: 0.34)).frame(width: 4.5, height: 4.5)
                        Circle().fill(Color(red: 1.0, green: 0.74, blue: 0.18)).frame(width: 4.5, height: 4.5)
                        Circle().fill(Color(red: 0.16, green: 0.78, blue: 0.25)).frame(width: 4.5, height: 4.5)
                    }
                    .offset(x: 33, y: 24.8)

                    // Строка 1 (нейтральная)
                    Circle()
                        .fill(DesktopDesignTokens.text.opacity(0.18))
                        .frame(width: 10, height: 10)
                        .offset(x: 37, y: 42)
                    RoundedRectangle(cornerRadius: 2.2)
                        .fill(DesktopDesignTokens.text.opacity(0.18))
                        .frame(width: 64, height: 4.5)
                        .offset(x: 53, y: 44.8)
                    Capsule()
                        .fill(DesktopDesignTokens.text.opacity(0.16))
                        .frame(width: 22, height: 10)
                        .offset(x: 204, y: 42)

                    // Строка 2 (выделенный GRAF + клик по тумблеру)
                    HStack(spacing: 6) {
                        MiniGrafAppBadge(size: 16, cornerRadius: 4.5)
                        Text(applicationName)
                            .font(.system(size: 10, weight: .semibold))
                            .foregroundStyle(DesktopDesignTokens.text)
                            .lineLimit(1)
                        Spacer(minLength: 4)
                        MiniAnimatedToggle(progress: frame.toggleProgress, width: 26, height: 13)
                    }
                    .padding(.horizontal, 7)
                    .frame(width: 198, height: 24)
                    .background(
                        DesktopDesignTokens.accentSolid.opacity(0.15),
                        in: RoundedRectangle(cornerRadius: 6, style: .continuous)
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: 6, style: .continuous)
                            .stroke(DesktopDesignTokens.accent.opacity(0.45), lineWidth: 1)
                    )
                    .offset(x: 33, y: 58)

                    // Строка 3 (нейтральная)
                    Circle()
                        .fill(DesktopDesignTokens.text.opacity(0.14))
                        .frame(width: 10, height: 10)
                        .offset(x: 37, y: 88)
                    RoundedRectangle(cornerRadius: 2.2)
                        .fill(DesktopDesignTokens.text.opacity(0.14))
                        .frame(width: 52, height: 4.5)
                        .offset(x: 53, y: 90.8)

                    // Курсор, кликающий по тумблеру
                    MacPointerArrow()
                        .frame(width: 14, height: 18)
                        .scaleEffect(frame.cursorScale, anchor: .topLeading)
                        .opacity(frame.cursorOpacity)
                        .offset(
                            x: 211 + frame.cursorOffset.width,
                            y: 70 + frame.cursorOffset.height
                        )
                }
                .frame(width: 264, height: 114, alignment: .topLeading)
                .scaleEffect(scale, anchor: .topLeading)
                .offset(x: xOffset, y: yOffset)
            }
        }
    }
}

// MARK: - Shared Vector Primitives

private struct CurvedFlowArrow: View {
    let dashPhase: CGFloat

    var body: some View {
        ZStack {
            Path { path in
                path.move(to: CGPoint(x: 65, y: 56))
                path.addCurve(
                    to: CGPoint(x: 112, y: 52),
                    control1: CGPoint(x: 80, y: 34),
                    control2: CGPoint(x: 96, y: 34)
                )
            }
            .stroke(
                DesktopDesignTokens.accent.opacity(0.85),
                style: StrokeStyle(lineWidth: 1.6, lineCap: .round, dash: [4, 3], dashPhase: -dashPhase)
            )

            Path { path in
                path.move(to: CGPoint(x: 107, y: 52))
                path.addLine(to: CGPoint(x: 113.5, y: 53.5))
                path.addLine(to: CGPoint(x: 111.5, y: 47))
            }
            .stroke(
                DesktopDesignTokens.accent.opacity(0.92),
                style: StrokeStyle(lineWidth: 1.6, lineCap: .round, lineJoin: .round)
            )
        }
    }
}

private struct MiniGrafAppBadge: View {
    let size: CGFloat
    let cornerRadius: CGFloat

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
                .fill(
                    LinearGradient(
                        colors: [
                            Color(red: 0.145, green: 0.125, blue: 0.22),
                            Color(red: 0.07, green: 0.06, blue: 0.10),
                        ],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    )
                )
                .overlay(
                    RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
                        .stroke(DesktopDesignTokens.accent.opacity(0.50), lineWidth: max(0.7, size * 0.035))
                )

            HStack(spacing: max(1.0, size * 0.10)) {
                Capsule()
                    .fill(Color(red: 0.67, green: 0.60, blue: 1.0))
                    .frame(width: max(1.4, size * 0.11), height: size * 0.36)
                Capsule()
                    .fill(Color(red: 0.67, green: 0.60, blue: 1.0))
                    .frame(width: max(1.4, size * 0.11), height: size * 0.62)
                Capsule()
                    .fill(Color(red: 0.67, green: 0.60, blue: 1.0))
                    .frame(width: max(1.4, size * 0.11), height: size * 0.44)
            }
        }
        .frame(width: size, height: size)
    }
}

private struct MiniAnimatedToggle: View {
    let progress: Double
    let width: CGFloat
    let height: CGFloat

    var body: some View {
        let knobSize = height - 3
        let travel = width - knobSize - 3
        ZStack(alignment: .leading) {
            Capsule(style: .continuous)
                .fill(DesktopDesignTokens.muted.opacity(0.45))
            Capsule(style: .continuous)
                .fill(DesktopDesignTokens.accentSolid)
                .opacity(progress)
            Circle()
                .fill(Color.white)
                .frame(width: knobSize, height: knobSize)
                .shadow(color: .black.opacity(0.24), radius: 1, y: 0.5)
                .offset(x: 1.5 + travel * CGFloat(progress))
        }
        .frame(width: width, height: height)
    }
}

private struct MacPointerArrow: View {
    var body: some View {
        Canvas { context, size in
            var path = Path()
            let sx = size.width / 14.0
            let sy = size.height / 18.0
            path.move(to: CGPoint(x: 1 * sx, y: 1 * sy))
            path.addLine(to: CGPoint(x: 1 * sx, y: 15 * sy))
            path.addLine(to: CGPoint(x: 4.8 * sx, y: 11.5 * sy))
            path.addLine(to: CGPoint(x: 7.5 * sx, y: 17.2 * sy))
            path.addLine(to: CGPoint(x: 9.8 * sx, y: 16.1 * sy))
            path.addLine(to: CGPoint(x: 7.1 * sx, y: 10.4 * sy))
            path.addLine(to: CGPoint(x: 11.8 * sx, y: 10.4 * sy))
            path.closeSubpath()

            context.fill(path, with: .color(.white))
            context.stroke(
                path,
                with: .color(Color(red: 0.08, green: 0.08, blue: 0.11)),
                style: StrokeStyle(lineWidth: 1.2, lineJoin: .round)
            )
        }
    }
}
