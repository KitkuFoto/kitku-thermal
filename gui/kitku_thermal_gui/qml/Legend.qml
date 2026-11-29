// Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

// Vertical colour scale: max on top, min at the bottom, intermediate ticks
// at palette indices 64/128/192 labelled with the temperature the current
// AGC maps there (the scale is not linear in temperature).
ColumnLayout {
    id: root
    spacing: 6
    property var stats: backend.stats
    readonly property var ticks: stats.ticks || []

    Label {
        Layout.alignment: Qt.AlignLeft
        text: root.stats.max
        color: Theme.hot
        font.family: Theme.mono; font.pixelSize: 13; font.weight: Font.DemiBold
    }
    Item {
        id: scaleBox
        Layout.fillHeight: true
        Layout.preferredWidth: 66
        readonly property bool roomy: height > 220

        Rectangle {
            id: bar
            x: 6
            width: 16
            height: parent.height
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
        Repeater {
            model: root.ticks
            Item {
                visible: modelData.major === true || scaleBox.roomy
                x: bar.x + bar.width
                y: Math.round(modelData.pos * scaleBox.height)
                width: scaleBox.width - x
                height: 1
                Rectangle {
                    width: modelData.major ? 7 : 5; height: 1
                    color: modelData.major ? Theme.muted : Theme.faint
                }
                Label {
                    x: 10
                    anchors.verticalCenter: parent.verticalCenter
                    text: modelData.text
                    color: modelData.major ? Theme.text : Theme.muted
                    font.family: Theme.mono
                    font.pixelSize: modelData.major ? 12 : 11
                }
            }
        }
    }
    Label {
        Layout.alignment: Qt.AlignLeft
        text: root.stats.min
        color: Theme.cold
        font.family: Theme.mono; font.pixelSize: 13; font.weight: Font.DemiBold
    }
    Label {
        Layout.alignment: Qt.AlignLeft
        Layout.leftMargin: 6
        text: root.stats.unit
        color: Theme.muted
        font.pixelSize: 11
    }
}
