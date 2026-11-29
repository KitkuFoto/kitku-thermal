// Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts
import "."

ApplicationWindow {
    id: win
    objectName: "mainWindow"
    width: 1440; height: 900
    minimumWidth: 1100; minimumHeight: 700
    visible: true
    title: "Kitku Thermal"
    color: Theme.bg

    Material.theme: Material.Dark
    Material.accent: Theme.accent
    Material.primary: Theme.surface
    Material.background: Theme.card
    Material.foreground: Theme.text

    property bool panelOpen: true
    property alias view: thermal
    property alias panel: side

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        TopBar {
            Layout.fillWidth: true
            panelOpen: win.panelOpen
            onTogglePanel: win.panelOpen = !win.panelOpen
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0

            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.margins: 16
                spacing: 14
                ThermalView {
                    id: thermal
                    objectName: "thermalView"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                }
                Legend {
                    Layout.fillHeight: true
                    Layout.preferredWidth: 72
                    Layout.topMargin: 52; Layout.bottomMargin: 8
                    visible: backend.frameId > 0
                }
            }

            SidePanel {
                id: side
                objectName: "sidePanel"
                Layout.fillHeight: true
                Layout.preferredWidth: win.panelOpen ? Math.min(380, Math.max(330, win.width * 0.24)) : 0
                visible: Layout.preferredWidth > 1
                Behavior on Layout.preferredWidth { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
            }
        }

        BottomBar { Layout.fillWidth: true }
    }

    Toast {
        id: toast
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 56
    }
    Connections {
        target: backend
        function onToast(msg) { toast.show(msg) }
    }
}
