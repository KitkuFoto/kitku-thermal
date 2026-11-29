// Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts
import "."

Rectangle {
    id: root
    property string title
    property string hint
    property bool expanded: false
    signal resetRequested()
    default property alias content: body.data

    color: Theme.card
    radius: Theme.radius
    border.color: expanded ? Qt.lighter(Theme.border, 1.25) : Theme.border
    implicitHeight: header.height + (expanded ? body.implicitHeight + 18 : 0)
    clip: true
    Behavior on implicitHeight { NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }

    Item {
        id: header
        width: parent.width
        height: 52
        MouseArea {
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: root.expanded = !root.expanded
        }
        Rectangle {
            width: 3; height: 18; radius: 2
            x: 0; anchors.verticalCenter: parent.verticalCenter
            color: Theme.accent
            visible: root.expanded
        }
        Column {
            anchors.left: parent.left; anchors.leftMargin: 16
            anchors.right: resetBtn.left; anchors.rightMargin: 6
            anchors.verticalCenter: parent.verticalCenter
            spacing: 1
            Label { text: root.title; font.pixelSize: 14; font.weight: Font.DemiBold; color: Theme.text }
            Label { text: root.hint; font.pixelSize: 11; color: Theme.faint; elide: Text.ElideRight; width: parent.width }
        }
        ToolButton {
            id: resetBtn
            anchors.right: chevron.left; anchors.verticalCenter: parent.verticalCenter
            visible: root.expanded
            text: "Domyślne"
            font.pixelSize: 11
            Material.foreground: Theme.muted
            onClicked: root.resetRequested()
            ToolTip.visible: hovered; ToolTip.text: "Przywróć wartości domyślne tej sekcji"
        }
        Label {
            id: chevron
            anchors.right: parent.right; anchors.rightMargin: 16
            anchors.verticalCenter: parent.verticalCenter
            text: "›"
            font.pixelSize: 20
            color: Theme.muted
            rotation: root.expanded ? 90 : 0
            Behavior on rotation { NumberAnimation { duration: 160 } }
        }
    }

    Column {
        id: body
        anchors.top: header.bottom
        anchors.left: parent.left; anchors.right: parent.right
        anchors.leftMargin: 16; anchors.rightMargin: 16
        spacing: 12
        opacity: root.expanded ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: 140 } }
    }
}
