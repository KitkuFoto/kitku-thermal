// Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import "."

// A point marker with a temperature tag; (px, py) is the centre in parent coordinates.
Item {
    id: root
    property real px: 0
    property real py: 0
    property color tint: "white"
    property string tag: ""
    property string value: ""
    property string unit: ""
    property int style: 0          // 0 ring, 1 crosshair, 2 pinned spot
    property real boundsW: parent ? parent.width : 0

    x: px; y: py
    width: 0; height: 0

    // ring
    Rectangle {
        visible: root.style !== 1
        width: 16; height: 16; radius: 8
        x: -8; y: -8
        color: "transparent"
        border.width: 2
        border.color: root.tint
        Rectangle { anchors.centerIn: parent; width: 4; height: 4; radius: 2; color: root.tint }
        Rectangle { anchors.fill: parent; anchors.margins: -1; radius: 9; color: "transparent"; border.color: "#80000000"; border.width: 1; z: -1 }
    }
    // crosshair arms
    Repeater {
        model: root.style === 0 ? 0 : 4
        Rectangle {
            readonly property bool horiz: index < 2
            readonly property int sgn: index % 2 === 0 ? -1 : 1
            width: horiz ? 9 : 2; height: horiz ? 2 : 9
            x: horiz ? (sgn < 0 ? -15 : 6) : -1
            y: horiz ? -1 : (sgn < 0 ? -15 : 6)
            color: root.tint
            border.color: "#66000000"; border.width: 0
        }
    }

    Rectangle {
        id: tagBox
        readonly property bool flip: root.px + 14 + width > root.boundsW
        x: flip ? -width - 14 : 14
        readonly property bool below: root.py - height - 6 < 0
        y: below ? 10 : -height - 6
        height: 22
        width: row.implicitWidth + 14
        radius: 6
        color: "#d9101318"
        border.color: Qt.rgba(root.tint.r, root.tint.g, root.tint.b, 0.7)
        Row {
            id: row
            anchors.centerIn: parent
            spacing: 5
            Label { text: root.tag; color: root.tint; font.pixelSize: 11; font.weight: Font.DemiBold; visible: root.tag !== "" }
            Label { text: root.value + (root.value === "—" ? "" : " " + root.unit); color: "white"; font.pixelSize: 12; font.family: Theme.mono }
        }
    }
}
