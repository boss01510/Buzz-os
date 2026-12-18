import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts

Controls.Dialog {
    id: dialog
    title: "Domain Frozen — Containment & Quarantine Review"
    modal: true
    width: 780
    height: 480

    readonly property var dbusBridge: (typeof buzzStoreBridge !== "undefined" && buzzStoreBridge) ? buzzStoreBridge : null
    property string domainName: "vlc"
    property string triggerReason: "watchpoint:EXE-IN-DATA"
    property string snapshotId: "14"

    background: Rectangle {
        color: "#1D2026"
        border.color: "#FFB300"
        border.width: 2
        radius: 8
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 12

        Controls.Label {
            text: "Domain '" + dialog.domainName + "' frozen in < 2s (" + dialog.triggerReason + "). Network cut & devices revoked."
            color: "#FFD54F"
            font.bold: true
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }

        // 3-pane forensic Quarantine Diff Tree
        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 8

            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                color: "#262A32"
                border.color: "#F28B82"
                radius: 6
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 8
                    Controls.Label { text: "Flagged Executables"; color: "#F28B82"; font.bold: true }
                    Controls.Label { text: "• payload.bin (ELF)"; color: "#E8E6E1"; font.family: "monospace" }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                color: "#262A32"
                border.color: "#717782"
                radius: 6
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 8
                    Controls.Label { text: "Modified Configs"; color: "#FFD54F"; font.bold: true }
                    Controls.Label { text: "• clean.cfg"; color: "#E8E6E1"; font.family: "monospace" }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                color: "#262A32"
                border.color: "#717782"
                radius: 6
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 8
                    Controls.Label { text: "Deleted Files"; color: "#9A9994"; font.bold: true }
                    Controls.Label { text: "(none)"; color: "#9A9994"; font.family: "monospace" }
                }
            }
        }

        RowLayout {
            Layout.alignment: Qt.AlignRight
            spacing: 10

            Controls.Button {
                text: "False Alarm: Unfreeze Untouched"
                onClicked: {
                    if (dialog.dbusBridge) {
                        dialog.dbusBridge.unfreezeDomain(dialog.domainName);
                    }
                    dialog.accept();
                }
            }

            Controls.Button {
                text: "Restore Snapshot " + dialog.snapshotId + " & Verify"
                onClicked: {
                    if (dialog.dbusBridge) {
                        dialog.dbusBridge.restoreDomain(dialog.domainName, dialog.snapshotId);
                    }
                    dialog.accept();
                }
                contentItem: Controls.Label {
                    text: parent.text
                    color: "#14161B"
                    font.bold: true
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    color: "#FFB300"
                    radius: 6
                    implicitWidth: 230
                    implicitHeight: 36
                }
            }
        }
    }
}
