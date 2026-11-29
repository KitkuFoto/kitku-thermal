// Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

ColumnLayout {
    id: root
    spacing: 6
    property var stats: backend.stats

    Label {
        Layout.alignment: Qt.AlignHCenter
        text: root.stats.max
        color: Theme.hot
        font.family: Theme.mono; font.pixelSize: 13; font.weight: Font.DemiBold
    }
    Item {
        Layout.fillHeight: true
        Layout.alignment: Qt.AlignHCenter
        Layout.preferredWidth: 18
        Rectangle {
            anchors.fill: parent
            radius: 5
            color: "transparent"
            border.color: Theme.border
            clip: true
            Image {
                anchors.fill: parent; anchors.margins: 1
                source: backend.params.palette ? "image://lut/" + backend.params.palette + "/v" : ""
                fillMode: Image.Stretch; smooth: true
            }
        }
        Rectangle { x: -5; width: 4; height: 1; y: parent.height / 2; color: Theme.faint }
    }
    Label {
        Layout.alignment: Qt.AlignHCenter
        text: root.stats.min
        color: Theme.cold
        font.family: Theme.mono; font.pixelSize: 13; font.weight: Font.DemiBold
    }
    Label {
        Layout.alignment: Qt.AlignHCenter
        text: root.stats.unit
        color: Theme.muted
        font.pixelSize: 11
    }
}
