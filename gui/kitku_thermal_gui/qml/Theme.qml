// Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
// SPDX-License-Identifier: MIT
pragma Singleton
import QtQuick

QtObject {
    readonly property color bg: "#0c0e12"
    readonly property color surface: "#13161c"
    readonly property color card: "#191d25"
    readonly property color cardHi: "#212632"
    readonly property color border: "#272d38"
    readonly property color text: "#e8ebf1"
    readonly property color muted: "#97a0b0"
    readonly property color faint: "#5f6878"
    readonly property color accent: "#ff7a2f"
    readonly property color cold: "#45a8ff"
    readonly property color hot: "#ff5050"
    readonly property color ok: "#37d083"
    readonly property color warn: "#f5b83d"
    readonly property color danger: "#ff5c5c"
    readonly property int radius: 10
    readonly property string mono: Qt.platform.os === "windows" ? "Cascadia Mono" : "DejaVu Sans Mono"
}
