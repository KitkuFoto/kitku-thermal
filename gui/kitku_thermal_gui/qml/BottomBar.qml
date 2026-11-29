// Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Rectangle {
    id: root
    implicitHeight: 38
    color: Theme.surface
    readonly property var st: backend.stats
    Rectangle { anchors.top: parent.top; width: parent.width; height: 1; color: Theme.border }

    component Chip: Row {
        property string name
        property string val
        property color tint: Theme.text
        spacing: 6
        Rectangle { width: 7; height: 7; radius: 4; color: parent.tint; anchors.verticalCenter: parent.verticalCenter }
        Label { text: parent.name; color: Theme.muted; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter }
        Label {
            text: parent.val + (parent.val === "—" || parent.val === "" ? "" : " " + root.st.unit)
            color: Theme.text; font.family: Theme.mono; font.pixelSize: 13
            anchors.verticalCenter: parent.verticalCenter
        }
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 18; anchors.rightMargin: 18
        spacing: 22
        Chip { name: "Min"; val: backend.frameId > 0 ? root.st.min : "—"; tint: Theme.cold }
        Chip { name: "Max"; val: backend.frameId > 0 ? root.st.max : "—"; tint: Theme.hot }
        Chip { name: "Środek"; val: backend.frameId > 0 ? root.st.center : "—"; tint: "white" }
        Chip { name: "Punkt"; val: backend.spotSet ? backend.spotText : "—"; tint: "#7dffb4" }
        Label {
            visible: backend.frameId > 0 && root.st.approx
            text: "≈ temperatura przybliżona"
            color: Theme.warn; font.pixelSize: 12; opacity: 0.85
        }
        Item { Layout.fillWidth: true }
        Label {
            text: backend.lastNuc ? "NUC: " + backend.lastNuc : ""
            color: Theme.faint; font.pixelSize: 12
        }
        Label {
            text: backend.frameId > 0 ? (root.st.width + "×" + root.st.height + " · " + backend.sourceName) : backend.sourceName
            color: Theme.faint; font.pixelSize: 12
            elide: Text.ElideMiddle
            Layout.maximumWidth: 360
        }
    }
}
