import QtQuick 2.0
import calamares.slideshow 1.0

Presentation {
    id: presentation

    Timer {
        id: advanceTimer
        interval: 6000
        running: presentation.activatedInCalamares
        repeat: true
        onTriggered: presentation.goToNextSlide()
    }

    function onActivate() {
        presentation.currentSlide = 0;
    }

    function onLeave() {}

    Slide {
        Rectangle {
            anchors.fill: parent
            color: "#14161B"
            Column {
                anchors.centerIn: parent
                width: parent.width * 0.8
                spacing: 14
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: "Cryptographically Verified A/B Base"
                    color: "#FFB300"
                    font.pixelSize: 24
                    font.bold: true
                }
                Text {
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    text: "Your core OS root lives in read-only dm-verity A/B slots with automatic rollback if any update fails verification."
                    color: "#E8E6E1"
                    font.pixelSize: 15
                }
            }
        }
    }

    Slide {
        Rectangle {
            anchors.fill: parent
            color: "#14161B"
            Column {
                anchors.centerIn: parent
                width: parent.width * 0.8
                spacing: 14
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: "Three Isolated Application Worlds"
                    color: "#FFB300"
                    font.pixelSize: 24
                    font.bold: true
                }
                Text {
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    text: "Run Linux apps, offline-by-default Windows prefixes, and Android containers in separate nftables and Btrfs snapshot domains."
                    color: "#E8E6E1"
                    font.pixelSize: 15
                }
            }
        }
    }
}
