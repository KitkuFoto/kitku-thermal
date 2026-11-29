// Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts
import "."

Rectangle {
    id: root
    color: Theme.surface
    clip: true
    property var expandedGroups: ({ "Wygładzanie": true })

    function setExpanded(name, on) {
        var m = Object.assign({}, expandedGroups); m[name] = on; expandedGroups = m
    }

    Rectangle { anchors.left: parent.left; width: 1; height: parent.height; color: Theme.border }

    ScrollView {
        id: scroll
        anchors.fill: parent
        anchors.leftMargin: 1
        contentWidth: availableWidth
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

        Column {
            width: scroll.availableWidth
            spacing: 10
            topPadding: 16; bottomPadding: 20

            Label {
                x: 18
                text: "USTAWIENIA OBRAZU"
                color: Theme.faint; font.pixelSize: 11; font.letterSpacing: 1.2; font.weight: Font.DemiBold
            }

            // profile card
            Rectangle {
                x: 12; width: parent.width - 24
                color: Theme.card; radius: Theme.radius; border.color: Theme.border
                implicitHeight: profile.implicitHeight + 28
                ColumnLayout {
                    id: profile
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                    anchors.margins: 14
                    spacing: 6
                    Label { text: "Wygładzanie / ostrość"; color: Theme.text; font.pixelSize: 13; font.weight: Font.DemiBold }
                    ComboBox {
                        id: presetBox
                        objectName: "presetBox"
                        Layout.fillWidth: true
                        model: backend.presetOptions
                        textRole: "label"
                        valueRole: "value"
                        currentIndex: {
                            var p = backend.preset
                            for (var i = 0; i < backend.presetOptions.length; ++i)
                                if (backend.presetOptions[i].value === p) return i
                            return -1
                        }
                        onActivated: function(i) { backend.applyPreset(backend.presetOptions[i].value) }
                    }
                    Label {
                        Layout.fillWidth: true
                        text: backend.preset === "custom" ? "Własne ustawienia – wybierz profil, aby wrócić do gotowych wartości."
                                                          : "Zmiana ustawienia oznaczonego kropką przełącza na „Własny”."
                        color: Theme.faint; font.pixelSize: 11; wrapMode: Text.WordWrap
                    }
                    Item { height: 4 }
                    Label { text: "Paleta"; color: Theme.text; font.pixelSize: 13; font.weight: Font.DemiBold }
                    PaletteCombo { Layout.fillWidth: true }
                }
            }

            Repeater {
                model: backend.groups
                Section {
                    objectName: "section_" + modelData.name
                    x: 12; width: parent.width - 24
                    title: modelData.name
                    hint: modelData.hint
                    expanded: root.expandedGroups[modelData.name] === true
                    onExpandedChanged: if (expanded !== (root.expandedGroups[modelData.name] === true)) root.setExpanded(modelData.name, expanded)
                    onResetRequested: backend.resetGroup(modelData.name)
                    Repeater {
                        model: modelData.items
                        ParamControl { spec: modelData; width: parent ? parent.width : 0 }
                    }
                }
            }
        }
    }
}
