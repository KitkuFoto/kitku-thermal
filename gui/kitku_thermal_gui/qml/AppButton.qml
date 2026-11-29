// Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import "."

AbstractButton {
    id: root
    property string variant: "secondary"   // primary | secondary | ghost
    property bool busy: false
    property int leftRadius: 8
    property int rightRadius: 8
    property string tip: ""

    implicitHeight: 36
    implicitWidth: Math.max(36, label.implicitWidth + (busy ? 46 : 28))
    hoverEnabled: true
    focusPolicy: Qt.TabFocus

    readonly property color fill: variant === "primary" ? Theme.accent
                                : variant === "secondary" ? Theme.cardHi : "transparent"

    background: Rectangle {
        topLeftRadius: root.leftRadius; bottomLeftRadius: root.leftRadius
        topRightRadius: root.rightRadius; bottomRightRadius: root.rightRadius
        color: !root.enabled ? (root.variant === "ghost" ? "transparent" : Theme.card)
             : root.down ? Qt.darker(root.fill === Qt.color("transparent") ? Theme.cardHi : root.fill, 1.15)
             : root.hovered ? (root.variant === "ghost" ? Theme.card : Qt.lighter(root.fill, 1.12))
             : root.fill
        border.color: root.variant === "secondary" ? Theme.border : "transparent"
        Behavior on color { ColorAnimation { duration: 90 } }
    }
    contentItem: Item {
        Row {
            anchors.centerIn: parent
            spacing: 8
            BusyIndicator {
                visible: root.busy; running: root.busy
                width: 20; height: 20
                anchors.verticalCenter: parent.verticalCenter
            }
            Label {
                id: label
                text: root.text
                anchors.verticalCenter: parent.verticalCenter
                font.pixelSize: 13
                font.weight: Font.DemiBold
                color: !root.enabled ? Theme.faint : root.variant === "primary" ? "#1b0d04" : Theme.text
            }
        }
    }
    ToolTip.visible: tip !== "" && hovered
    ToolTip.delay: 450
    ToolTip.text: tip
}
