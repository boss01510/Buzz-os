import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts

// Minimalist Plasma Top-Bar Fortress HUD Pill (< 2 MB overhead)
Rectangle {
    id: hudPill
    implicitWidth: row.implicitWidth + 20
    implicitHeight: 28
    radius: 14
    color: "#1D2026"
    border.color: alertActive ? "#FFB300" : "#81C995"
    border.width: 1

    readonly property var dbusBridge: (typeof buzzStoreBridge !== "undefined" && buzzStoreBridge) ? buzzStoreBridge : null
    property string targetDomain: "vlc"
    property int activeDomains: 3
    property int usedMemoryMb: 1280
    property int budgetMb: 2000
    property bool alertActive: false

    Component.onCompleted: {
        if (dbusBridge) {
            try {
                var domains = JSON.parse(dbusBridge.listDomainsJson());
                activeDomains = domains.length;
                if (domains.length > 0) {
                    targetDomain = domains[0].name;
                }
            } catch (err) {
                console.warn("HUD pill D-Bus sync failed:", err);
            }
        }
    }

    RowLayout {
        id: row
        anchors.centerIn: parent
        spacing: 8

        Rectangle {
            width: 8
            height: 8
            radius: 4
            color: hudPill.alertActive ? "#FFB300" : "#81C995"
        }

        Controls.Label {
            text: "FORTRESS " + hudPill.activeDomains + " DOMAINS · " + hudPill.usedMemoryMb + "/" + hudPill.budgetMb + " MB"
            color: "#E8E6E1"
            font.pixelSize: 11
            font.bold: true
        }

        Controls.Button {
            text: "Freeze"
            implicitHeight: 20
            implicitWidth: 54
            onClicked: {
                if (hudPill.dbusBridge) {
                    hudPill.dbusBridge.freezeDomain(hudPill.targetDomain, "hud:manual");
                    hudPill.alertActive = true;
                }
            }
            contentItem: Controls.Label {
                text: parent.text
                color: "#14161B"
                font.pixelSize: 10
                font.bold: true
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
            }
            background: Rectangle {
                color: "#FFB300"
                radius: 4
            }
        }
    }
}
