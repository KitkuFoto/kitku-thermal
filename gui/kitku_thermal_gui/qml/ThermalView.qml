// Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts
import "."

Item {
    id: outer
    property bool smoothDisplay: false
    property bool showMarkers: true
    property bool showCenter: true

    // view toolbar
    Rectangle {
        id: toolbar
        anchors.left: parent.left; anchors.top: parent.top
        height: 34; radius: 9
        width: tools.implicitWidth + 8
        color: Theme.surface; border.color: Theme.border
        RowLayout {
            id: tools
            anchors.centerIn: parent
            spacing: 2
            Repeater {
                model: [
                    { text: "Piksele", on: !outer.smoothDisplay, act: function() { outer.smoothDisplay = false } },
                    { text: "Gładko", on: outer.smoothDisplay, act: function() { outer.smoothDisplay = true } }
                ]
                delegate: Rectangle {
                    implicitWidth: lbl.implicitWidth + 20; implicitHeight: 26; radius: 6
                    color: modelData.on ? Theme.accent : (ma.containsMouse ? Theme.cardHi : "transparent")
                    Label { id: lbl; anchors.centerIn: parent; text: modelData.text; font.pixelSize: 12
                            color: modelData.on ? "#1a0d05" : Theme.muted; font.weight: modelData.on ? Font.DemiBold : Font.Normal }
                    MouseArea { id: ma; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: modelData.act() }
                    ToolTip.visible: ma.containsMouse; ToolTip.delay: 500
                    ToolTip.text: modelData.text === "Piksele" ? "Skalowanie podglądu bez interpolacji" : "Skalowanie podglądu z interpolacją"
                }
            }
            Rectangle { width: 1; height: 18; color: Theme.border; Layout.leftMargin: 4; Layout.rightMargin: 4 }
            Repeater {
                model: [
                    { text: "Min / Max", on: outer.showMarkers, act: function() { outer.showMarkers = !outer.showMarkers } },
                    { text: "Środek", on: outer.showCenter, act: function() { outer.showCenter = !outer.showCenter } }
                ]
                delegate: Rectangle {
                    implicitWidth: lbl2.implicitWidth + 20; implicitHeight: 26; radius: 6
                    color: modelData.on ? Theme.cardHi : (ma2.containsMouse ? Theme.card : "transparent")
                    border.color: modelData.on ? Theme.border : "transparent"
                    Label { id: lbl2; anchors.centerIn: parent; text: modelData.text; font.pixelSize: 12
                            color: modelData.on ? Theme.text : Theme.faint }
                    MouseArea { id: ma2; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: modelData.act() }
                }
            }
        }
    }

    Label {
        anchors.right: parent.right; anchors.verticalCenter: toolbar.verticalCenter
        anchors.left: toolbar.right; anchors.leftMargin: 16
        horizontalAlignment: Text.AlignRight
        elide: Text.ElideRight
        text: "Kliknij obraz, aby przypiąć punkt pomiaru · prawy przycisk usuwa"
        color: Theme.faint; font.pixelSize: 12
    }

    Rectangle {
        id: root
        readonly property bool smoothDisplay: outer.smoothDisplay
        readonly property bool showMarkers: outer.showMarkers
        readonly property bool showCenter: outer.showCenter
        anchors.top: toolbar.bottom; anchors.topMargin: 10
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        readonly property var st: backend.stats
        readonly property real pw: img.paintedWidth
        readonly property real ph: img.paintedHeight
        readonly property real ox: (width - pw) / 2
        readonly property real oy: (height - ph) / 2
        readonly property bool hasFrame: backend.frameId > 0 && backend.state !== "disconnected"

        function px(nx) { return ox + nx * pw }
        function py(ny) { return oy + ny * ph }

        color: "#06070a"
        radius: 12
        border.color: Theme.border
        clip: true

        Image {
            id: img
            anchors.fill: parent
            anchors.margins: 1
            visible: root.hasFrame
            source: backend.frameId > 0 ? "image://thermal/" + backend.frameId : ""
            cache: false
            asynchronous: false
            fillMode: Image.PreserveAspectFit
            smooth: root.smoothDisplay
            mipmap: false
        }

        // Overlays live in the image's coordinate frame (offset by its 1px margin).
        Item {
            id: overlay
            anchors.fill: img
            visible: root.hasFrame

            Marker {
                visible: root.showCenter
                style: 1
                tint: "white"
                tag: "Środek"
                value: root.st.center
                unit: root.st.unit
                px: root.px(0.5) - 1; py: root.py(0.5) - 1
                boundsW: overlay.width
            }
            Marker {
                visible: root.showMarkers && root.st.valid
                tint: Theme.cold
                tag: "Min"
                value: root.st.min
                unit: root.st.unit
                px: root.px(root.st.minPos[0]) - 1; py: root.py(root.st.minPos[1]) - 1
                boundsW: overlay.width
            }
            Marker {
                visible: root.showMarkers && root.st.valid
                tint: Theme.hot
                tag: "Max"
                value: root.st.max
                unit: root.st.unit
                px: root.px(root.st.maxPos[0]) - 1; py: root.py(root.st.maxPos[1]) - 1
                boundsW: overlay.width
            }
            Marker {
                visible: backend.spotSet
                style: 2
                tint: "#7dffb4"
                tag: "Punkt"
                value: backend.spotText
                unit: root.st.unit
                px: root.px(backend.spotPos[0]) - 1; py: root.py(backend.spotPos[1]) - 1
                boundsW: overlay.width
            }

            MouseArea {
                id: mouse
                x: root.ox - 1; y: root.oy - 1
                width: root.pw; height: root.ph
                hoverEnabled: true
                acceptedButtons: Qt.LeftButton | Qt.RightButton
                cursorShape: Qt.CrossCursor
                property string hoverText: "—"
                function refresh() {
                    if (containsMouse) hoverText = backend.tempAtNorm(mouseX / width, mouseY / height)
                }
                onPositionChanged: refresh()
                onClicked: function(m) {
                    if (m.button === Qt.RightButton) backend.clearSpot()
                    else backend.setSpot(m.x / width, m.y / height)
                }
                Connections { target: backend; function onFrameChanged() { mouse.refresh() } }
            }

            Rectangle {
                visible: mouse.containsMouse
                x: Math.min(mouse.x + mouse.mouseX + 16, overlay.width - width - 4)
                y: Math.max(4, mouse.y + mouse.mouseY - height - 12)
                width: hoverLabel.implicitWidth + 16; height: 24; radius: 6
                color: "#e6101318"; border.color: "#55ffffff"
                Label {
                    id: hoverLabel
                    anchors.centerIn: parent
                    text: mouse.hoverText + (mouse.hoverText === "—" ? "" : " " + root.st.unit)
                    color: "white"; font.family: Theme.mono; font.pixelSize: 12
                }
            }
        }

        // NUC veil
        Rectangle {
            anchors.fill: parent
            color: "#99000000"
            visible: backend.nucRunning && root.hasFrame
            Column {
                anchors.centerIn: parent; spacing: 10
                BusyIndicator { anchors.horizontalCenter: parent.horizontalCenter; running: parent.visible }
                Label { text: "Kalibracja NUC…"; color: "white"; font.pixelSize: 14; anchors.horizontalCenter: parent.horizontalCenter }
            }
        }

        // empty / connecting state
        Column {
            anchors.centerIn: parent
            spacing: 12
            visible: !root.hasFrame
            BusyIndicator {
                anchors.horizontalCenter: parent.horizontalCenter
                running: !root.hasFrame && (backend.state === "connecting" || backend.state === "connected")
                visible: running
            }
            Label {
                anchors.horizontalCenter: parent.horizontalCenter
                text: backend.state === "connected" ? (backend.nucRunning ? "Kalibracja NUC…" : "Czekam na pierwszą klatkę…")
                     : backend.state === "connecting" ? "Łączenie z kamerą…"
                     : backend.state === "error" ? backend.stateText
                     : "Wybierz źródło obrazu i kliknij Połącz"
                color: Theme.muted; font.pixelSize: 14
            }
        }
    }
}
