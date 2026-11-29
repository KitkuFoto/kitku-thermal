// Copyright (c) 2026 Michał (Kitku) <73398738+KitkuFoto@users.noreply.github.com>
// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import "."

Rectangle {
    id: root
    function show(msg) { label.text = msg; opacity = 1; hide.restart() }
    height: 38; radius: 10
    width: label.implicitWidth + 32
    color: "#f01f242e"; border.color: Theme.border
    opacity: 0
    visible: opacity > 0
    Behavior on opacity { NumberAnimation { duration: 180 } }
    Label { id: label; anchors.centerIn: parent; color: Theme.text; font.pixelSize: 13 }
    Timer { id: hide; interval: 2800; onTriggered: root.opacity = 0 }
}
