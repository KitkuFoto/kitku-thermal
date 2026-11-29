// Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Item {
    id: root
    property var spec: ({})
    readonly property var value: backend.params[spec.key]
    readonly property bool active: !spec.depKey || backend.params[spec.depKey] === spec.depValue

    implicitHeight: loader.item ? loader.item.implicitHeight : 0
    enabled: active
    opacity: active ? 1.0 : 0.42

    function fmt(v) {
        if (v === undefined || v === null) return "—"
        return Number(v).toFixed(spec.decimals)
    }

    Loader {
        id: loader
        width: parent.width
        sourceComponent: spec.type === "bool" ? boolComp : (spec.type === "enum" ? enumComp : numComp)
    }

    Component {
        id: numComp
        ColumnLayout {
            spacing: 0
            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                Rectangle {
                    visible: spec.presetKey === true
                    width: 5; height: 5; radius: 3
                    color: Theme.accent; opacity: 0.8
                    ToolTip.visible: dotArea.containsMouse
                    ToolTip.text: "Należy do profilu wygładzania"
                    MouseArea { id: dotArea; anchors.fill: parent; anchors.margins: -4; hoverEnabled: true }
                }
                Label {
                    Layout.fillWidth: true
                    text: spec.label
                    color: Theme.text
                    font.pixelSize: 13
                    elide: Text.ElideRight
                }
                Label {
                    text: root.fmt(root.value)
                    color: slider.pressed ? Theme.accent : Theme.muted
                    font.family: Theme.mono
                    font.pixelSize: 12
                }
            }
            Slider {
                id: slider
                Layout.fillWidth: true
                Layout.leftMargin: -6; Layout.rightMargin: -6
                from: spec.min; to: spec.max
                stepSize: spec.step
                snapMode: Slider.SnapAlways
                value: root.value === undefined ? spec.min : root.value
                onMoved: backend.setParam(spec.key, value)
            }
        }
    }

    Component {
        id: boolComp
        RowLayout {
            spacing: 6
            Rectangle {
                visible: spec.presetKey === true
                width: 5; height: 5; radius: 3
                color: Theme.accent; opacity: 0.8
            }
            Label {
                Layout.fillWidth: true
                text: spec.label
                color: Theme.text
                font.pixelSize: 13
                elide: Text.ElideRight
            }
            Switch {
                Layout.rightMargin: -8
                checked: root.value === true
                onToggled: backend.setParam(spec.key, checked)
            }
        }
    }

    Component {
        id: enumComp
        ColumnLayout {
            spacing: 4
            RowLayout {
                spacing: 6
                Rectangle {
                    visible: spec.presetKey === true
                    width: 5; height: 5; radius: 3
                    color: Theme.accent; opacity: 0.8
                }
                Label { text: spec.label; color: Theme.text; font.pixelSize: 13 }
            }
            ComboBox {
                Layout.fillWidth: true
                model: spec.optionLabels
                currentIndex: spec.options ? spec.options.indexOf(root.value) : -1
                onActivated: function(i) { backend.setParam(spec.key, spec.options[i]) }
            }
        }
    }
}
