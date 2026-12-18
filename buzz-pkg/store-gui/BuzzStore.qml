import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.ApplicationWindow {
    id: root
    title: "Buzz Store — Fortress Edition"
    width: 1040
    height: 700

    // Design tokens from branding/tokens.json (Sleek Modern Dark)
    readonly property color tokBackground: "#14161B"
    readonly property color tokSurface: "#1D2026"
    readonly property color tokElevated: "#262A32"
    readonly property color tokText: "#E8E6E1"
    readonly property color tokMuted: "#9A9994"
    readonly property color tokOutline: "#717782"
    readonly property color tokAccent: "#FFB300"
    readonly property color tokSuccess: "#81C995"
    readonly property color tokWarning: "#FFD54F"
    readonly property color tokError: "#F28B82"

    color: tokBackground

    // Bound to org.buzzos.pkg via store_dbus_bridge.py (falls back to catalog.json in standalone previews).
    readonly property var dbusBridge: (typeof buzzStoreBridge !== "undefined" && buzzStoreBridge) ? buzzStoreBridge : null
    property string statusMessage: dbusBridge ? "Connected to org.buzzos.pkg D-Bus" : "Preview mode (catalog.json)"
    property var allRows: []

    ListModel { id: catalogModel }

    function selectedRuntimeKey() {
        var idx = runtimeFilter.currentIndex;
        if (idx === 1) return "linux";
        if (idx === 2) return "windows";
        if (idx === 3) return "android";
        if (idx === 4) return "vm";
        return "";
    }

    function applyFilter() {
        catalogModel.clear();
        var q = searchBox.text.trim().toLowerCase();
        var rt = selectedRuntimeKey();
        if (dbusBridge && q.length > 0) {
            try {
                var hits = JSON.parse(dbusBridge.searchJson(q, rt));
                var hitIds = {};
                for (var j = 0; j < hits.length; j++) {
                    hitIds[hits[j].app_id] = true;
                }
                for (var k = 0; k < allRows.length; k++) {
                    if (hitIds[allRows[k].appId]) {
                        catalogModel.append(allRows[k]);
                    }
                }
                return;
            } catch (err) {
                console.warn("Buzz Store D-Bus search error:", err);
            }
        }
        for (var i = 0; i < allRows.length; i++) {
            var r = allRows[i];
            if (rt && (!r.primaryRuntime || r.runtime.toLowerCase().indexOf(rt === "vm" ? "windows vm" : rt) === -1)) {
                continue;
            }
            if (q && (r.name + " " + r.appId + " " + (r.summary || "")).toLowerCase().indexOf(q) === -1) {
                continue;
            }
            catalogModel.append(r);
        }
    }

    function loadCatalog() {
        if (dbusBridge) {
            try {
                allRows = JSON.parse(dbusBridge.storeRowsJson());
                applyFilter();
                statusMessage = "Connected to org.buzzos.pkg (" + allRows.length + " apps)";
                return;
            } catch (err) {
                statusMessage = "D-Bus load failed: " + err;
            }
        }
        var xhr = new XMLHttpRequest();
        xhr.open("GET", "catalog.json");
        xhr.onreadystatechange = function () {
            if (xhr.readyState !== XMLHttpRequest.DONE) {
                return;
            }
            if (xhr.status !== 200 && xhr.status !== 0) {
                console.warn("Buzz Store: catalog load failed", xhr.status);
                return;
            }
            allRows = JSON.parse(xhr.responseText);
            applyFilter();
        };
        xhr.send();
    }

    Component.onCompleted: loadCatalog()

    pageStack.initialPage: Kirigami.ScrollablePage {
        title: "Applications"
        background: Rectangle { color: root.tokBackground }

        header: Controls.ToolBar {
            background: Rectangle { color: root.tokSurface }
            RowLayout {
                anchors.fill: parent
                anchors.margins: 8
                spacing: 12

                Controls.TextField {
                    id: searchBox
                    Layout.fillWidth: true
                    placeholderText: "Local catalog search (zero queries leave device)..."
                    color: root.tokText
                    onTextChanged: root.applyFilter()
                    background: Rectangle {
                        color: root.tokElevated
                        border.color: root.tokOutline
                        radius: 6
                    }
                }

                Controls.ComboBox {
                    id: runtimeFilter
                    model: ["All Runtimes", "Linux", "Windows (Wine)", "Android (Waydroid)", "Windows VM"]
                    onActivated: root.applyFilter()
                }

                Controls.Label {
                    text: root.statusMessage
                    color: root.tokMuted
                    font.pixelSize: 11
                }
            }
        }

        ListView {
            id: catalogList
            spacing: 10
            model: catalogModel

            delegate: Rectangle {
                width: catalogList.width
                height: 112
                radius: 8
                color: root.tokSurface
                border.color: root.tokOutline

                RowLayout {
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 14

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4

                        RowLayout {
                            spacing: 8
                            Controls.Label {
                                text: model.name
                                color: root.tokText
                                font.bold: true
                                font.pixelSize: 16
                            }
                            Rectangle {
                                radius: 4
                                color: root.tokElevated
                                border.color: model.trustTier === "Community" ? root.tokWarning : root.tokSuccess
                                implicitWidth: badgeLabel.implicitWidth + 12
                                implicitHeight: 22
                                Controls.Label {
                                    id: badgeLabel
                                    anchors.centerIn: parent
                                    text: model.trustTier + " · " + model.compatTier
                                    color: model.trustTier === "Community" ? root.tokWarning : root.tokSuccess
                                    font.pixelSize: 11
                                }
                            }
                        }

                        Controls.Label {
                            text: model.runtime + " | Default Net: " + model.netDefault
                                  + " | Min RAM: " + model.minRamMb + " MB"
                                  + (model.installed ? " | Installed" : "")
                            color: root.tokMuted
                            font.pixelSize: 12
                        }
                    }

                    Controls.Button {
                        text: model.installed ? "Remove Domain" : "Install in Domain"
                        onClicked: {
                            if (!root.dbusBridge) {
                                root.statusMessage = "D-Bus unavailable in standalone preview";
                                return;
                            }
                            if (model.installed) {
                                var ok = root.dbusBridge.removeApp(model.appId);
                                root.statusMessage = ok ? ("Removed " + model.name) : ("Failed to remove " + model.name);
                            } else {
                                var res = JSON.parse(root.dbusBridge.installApp(model.appId, model.primaryRuntime || ""));
                                root.statusMessage = "Install " + model.name + ": " + res.state + (res.error_message ? " (" + res.error_message + ")" : "");
                            }
                            root.loadCatalog();
                        }
                        // WCAG 2.2 AA: dark #14161B text on #FFB300 amber accent (10.08:1)
                        contentItem: Controls.Label {
                            text: parent.text
                            color: root.tokBackground
                            font.bold: true
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }
                        background: Rectangle {
                            color: root.tokAccent
                            radius: 6
                            implicitWidth: 148
                            implicitHeight: 36
                        }
                    }
                }
            }
        }
    }
}
