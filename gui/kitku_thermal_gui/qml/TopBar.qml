// Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts
import "."

Rectangle {
    id: root
    property bool panelOpen: true
    signal togglePanel()

    implicitHeight: 60
    color: Theme.surface
    Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.border }

    readonly property color stateColor: backend.nucRunning ? Theme.warn
        : backend.state === "connected" ? Theme.ok
        : backend.state === "connecting" ? Theme.warn
        : backend.state === "error" ? Theme.danger : Theme.faint

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 18; anchors.rightMargin: 14
        spacing: 10

        // brand
        Rectangle {
            width: 28; height: 28; radius: 8
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0.0; color: "#3a1c6e" }
                GradientStop { position: 0.55; color: "#e2462c" }
                GradientStop { position: 1.0; color: "#ffd25a" }
            }
            Rectangle { anchors.centerIn: parent; width: 10; height: 10; radius: 5; color: "transparent"; border.color: "white"; border.width: 2 }
        }
        Column {
            spacing: 0
            Label { text: "Kitku Thermal"; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.text }
            Label { text: "Xinfrared T2S+"; font.pixelSize: 11; color: Theme.faint }
        }
        Rectangle { width: 1; height: 28; color: Theme.border; Layout.leftMargin: 8; Layout.rightMargin: 4 }

        ComboBox {
            id: devices
            Layout.fillWidth: true
            Layout.minimumWidth: 170
            Layout.maximumWidth: 300
            implicitHeight: 44
            topInset: 2; bottomInset: 2
            model: backend.devices
            textRole: "name"
            valueRole: "id"
            displayText: currentIndex >= 0 ? currentText : "Brak źródeł"
            currentIndex: {
                var id = backend.sourceId
                for (var i = 0; i < backend.devices.length; ++i)
                    if (backend.devices[i].id === id) return i
                return backend.devices.length > 0 ? 0 : -1
            }
            ToolTip.visible: hovered && !popup.visible; ToolTip.delay: 600
            ToolTip.text: "Źródło obrazu: kamera USB albo nagranie"
        }
        ToolButton {
            text: "↻"
            font.pixelSize: 18
            Layout.leftMargin: -6
            onClicked: backend.refreshDevices()
            ToolTip.visible: hovered; ToolTip.text: "Odśwież listę urządzeń"
        }
        AppButton {
            readonly property bool live: backend.state === "connected" && devices.currentValue === backend.sourceId
            text: live ? "Rozłącz" : "Połącz"
            variant: live ? "secondary" : "primary"
            enabled: backend.state !== "connecting" && devices.currentIndex >= 0
            onClicked: live ? backend.disconnectSource() : backend.connectSource(devices.currentValue)
        }

        Rectangle {
            Layout.leftMargin: 4
            height: 28; radius: 14
            width: pill.implicitWidth + 24
            color: Qt.rgba(root.stateColor.r, root.stateColor.g, root.stateColor.b, 0.13)
            border.color: Qt.rgba(root.stateColor.r, root.stateColor.g, root.stateColor.b, 0.45)
            Row {
                id: pill
                anchors.centerIn: parent
                spacing: 7
                Rectangle {
                    width: 8; height: 8; radius: 4; color: root.stateColor
                    anchors.verticalCenter: parent.verticalCenter
                    SequentialAnimation on opacity {
                        running: backend.state === "connecting" || backend.nucRunning
                        loops: Animation.Infinite
                        alwaysRunToEnd: true
                        NumberAnimation { to: 0.25; duration: 450 }
                        NumberAnimation { to: 1.0; duration: 450 }
                    }
                }
                Label {
                    text: backend.nucRunning ? "Kalibracja NUC" : backend.stateText
                    color: Theme.text; font.pixelSize: 12
                    elide: Text.ElideRight
                    width: Math.min(implicitWidth, 220)
                }
            }
        }
        Label {
            visible: backend.state === "connected"
            text: backend.fps.toFixed(1) + " kl/s"
            color: Theme.muted
            font.family: Theme.mono; font.pixelSize: 12
        }

        Item { Layout.fillWidth: true; Layout.minimumWidth: 0 }

        // units
        Rectangle {
            height: 32; radius: 8
            width: unitsRow.implicitWidth + 6
            color: Theme.card; border.color: Theme.border
            Row {
                id: unitsRow
                anchors.centerIn: parent
                spacing: 2
                Repeater {
                    model: ["C", "F"]
                    Rectangle {
                        readonly property bool on: backend.params.units === modelData
                        width: 38; height: 26; radius: 6
                        color: on ? Theme.cardHi : "transparent"
                        border.color: on ? Theme.accent : "transparent"
                        Label { anchors.centerIn: parent; text: "°" + modelData; color: parent.on ? Theme.text : Theme.faint; font.pixelSize: 13; font.weight: Font.DemiBold }
                        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: backend.setParam("units", modelData) }
                    }
                }
            }
        }

        // NUC with mode menu
        Row {
            spacing: 1
            AppButton {
                id: nucBtn
                objectName: "nucButton"
                text: backend.nucRunning ? "Kalibracja…" : "NUC"
                busy: backend.nucRunning
                rightRadius: 0
                enabled: backend.state === "connected" && !backend.nucRunning
                tip: "Kalibracja migawką (przesłona zamyka się na chwilę)" + (backend.lastNuc ? "\nOstatnia: " + backend.lastNuc : "")
                onClicked: backend.runNuc()
            }
            AppButton {
                width: 30
                text: "▾"
                leftRadius: 0
                enabled: nucBtn.enabled
                tip: "Tryb kalibracji"
                onClicked: nucMenu.open()
                Menu {
                    id: nucMenu
                    y: parent.height + 4
                    MenuItem { text: "NUC migawką"; onTriggered: backend.runNuc() }
                    MenuItem { text: "NUC z jednolitej sceny"; onTriggered: backend.runUniformNuc() }
                }
            }
        }

        AppButton {
            objectName: "snapshotButton"
            text: "Zdjęcie"
            variant: "primary"
            enabled: backend.state === "connected" && backend.frameId > 0
            tip: "Zapisz PNG i dane surowe do: " + backend.snapshotDir
            onClicked: backend.takeSnapshot()
        }
        ToolButton {
            text: root.panelOpen ? "⟩⟩" : "⟨⟨"
            font.pixelSize: 13
            onClicked: root.togglePanel()
            ToolTip.visible: hovered; ToolTip.text: root.panelOpen ? "Ukryj ustawienia" : "Pokaż ustawienia"
        }
    }
}
