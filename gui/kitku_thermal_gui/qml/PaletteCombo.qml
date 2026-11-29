// Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

ComboBox {
    id: cb
    model: backend.palettes
    textRole: "label"
    valueRole: "value"
    currentIndex: {
        var p = backend.params.palette
        for (var i = 0; i < backend.palettes.length; ++i)
            if (backend.palettes[i].value === p) return i
        return -1
    }
    onActivated: function(i) { backend.setParam("palette", backend.palettes[i].value) }

    contentItem: RowLayout {
        spacing: 10
        Rectangle {
            Layout.leftMargin: 12
            width: 56; height: 14; radius: 3
            color: "transparent"; border.color: Theme.border
            clip: true
            Image {
                anchors.fill: parent; anchors.margins: 1
                source: cb.currentIndex >= 0 ? "image://lut/" + backend.palettes[cb.currentIndex].value + "/h" : ""
                fillMode: Image.Stretch; smooth: true
            }
        }
        Label {
            Layout.fillWidth: true
            text: cb.displayText
            color: Theme.text
            elide: Text.ElideRight
            verticalAlignment: Text.AlignVCenter
        }
    }

    delegate: ItemDelegate {
        width: ListView.view ? ListView.view.width : cb.width
        highlighted: cb.highlightedIndex === index
        contentItem: RowLayout {
            spacing: 10
            Rectangle {
                width: 72; height: 14; radius: 3
                color: "transparent"; border.color: Theme.border
                clip: true
                Image {
                    anchors.fill: parent; anchors.margins: 1
                    source: "image://lut/" + modelData.value + "/h"
                    fillMode: Image.Stretch; smooth: true
                }
            }
            Label { text: modelData.label; color: Theme.text; Layout.fillWidth: true }
        }
    }
}
