// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as QQC2
import QtQuick.Dialogs
import org.kde.kirigami as Kirigami

Kirigami.ApplicationWindow {
    id: root

    required property var backend
    function t(text) { return backend.tr_(text) }

    title: "ARMistizio"
    width: Kirigami.Units.gridUnit * 44
    height: Kirigami.Units.gridUnit * 32
    minimumWidth: Kirigami.Units.gridUnit * 18
    minimumHeight: Kirigami.Units.gridUnit * 18

    pageStack.initialPage: programsPage
    pageStack.globalToolBar.style: Kirigami.ApplicationHeaderStyle.ToolBar

    Connections {
        target: root.backend
        function onConfirmRequested(question, details) {
            confirmDialog.program = ""
            confirmDialog.title = question
            confirmDialog.text = details
            confirmDialog.open()
        }
        function onForceRequested(program, question) {
            confirmDialog.program = program
            confirmDialog.title = root.t("Force stop")
            confirmDialog.text = question
            confirmDialog.open()
        }
        function onChoiceRequested(question, options) {
            choiceDialog.title = question
            choiceDialog.options = options
            choiceDialog.reply = "n"
            choiceDialog.open()
        }
        function onFinished(success, text) {
            textDialog.show(root.t(success ? "Done" : "Something went wrong"), text, false)
        }
        function onMessage(title, text) { textDialog.show(title, text, false) }
    }

    // --- dialogs -----------------------------------------------------------

    Kirigami.Dialog {
        id: confirmDialog
        property string text
        property string program  // to end at once; empty: a question of the command
        property bool accepted_: false
        preferredWidth: Kirigami.Units.gridUnit * 30
        padding: Kirigami.Units.largeSpacing
        standardButtons: Kirigami.Dialog.NoButton
        closePolicy: QQC2.Popup.CloseOnEscape
        customFooterActions: [
            Kirigami.Action {
                text: root.t("Yes")
                icon.name: "dialog-ok"
                onTriggered: { confirmDialog.accepted_ = true; confirmDialog.close() }
            },
            Kirigami.Action {
                text: root.t("Cancel")
                icon.name: "dialog-cancel"
                onTriggered: confirmDialog.close()
            }
        ]
        onOpened: accepted_ = false
        onClosed: {
            if (program === "")
                root.backend.answer(accepted_ ? "y" : "n")
            else if (accepted_)
                root.backend.stop(program, true)
        }
        QQC2.Label { text: confirmDialog.text; wrapMode: Text.Wrap; textFormat: Text.PlainText }
    }

    Kirigami.Dialog {
        id: choiceDialog
        property var options: []
        property string reply: "n"
        preferredWidth: Kirigami.Units.gridUnit * 30
        standardButtons: Kirigami.Dialog.Cancel
        onClosed: root.backend.answer(reply)
        ListView {
            implicitHeight: count * Kirigami.Units.gridUnit * 2.5
            model: choiceDialog.options
            delegate: QQC2.ItemDelegate {
                required property string modelData
                required property int index
                width: ListView.view.width
                height: Kirigami.Units.gridUnit * 2.5
                text: modelData
                icon.name: "application-x-executable"
                onClicked: {
                    choiceDialog.reply = String(index + 1)
                    choiceDialog.close()
                }
            }
        }
    }

    Kirigami.Dialog {
        id: textDialog
        property string text
        property bool code: false
        readonly property string command: code ? "" : root.backend.commandIn(text)
        function show(title, text, code) {
            textDialog.title = title
            textDialog.text = text
            textDialog.code = code
            open()
        }
        preferredWidth: Kirigami.Units.gridUnit * (code ? 40 : 30)
        padding: Kirigami.Units.largeSpacing
        standardButtons: Kirigami.Dialog.Close
        customFooterActions: [
            Kirigami.Action {
                visible: textDialog.command !== ""
                text: root.t("Copy command")
                icon.name: "edit-copy"
                onTriggered: root.backend.copy(textDialog.command)
            }
        ]
        Kirigami.SelectableLabel {
            text: textDialog.text
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            font.family: textDialog.code ? "monospace" : Kirigami.Theme.defaultFont.family
        }
    }

    FileDialog {
        id: fileDialog
        title: root.t("Choose a program for PC")
        nameFilters: [root.t("Programs for PC") + " (*.deb *.AppImage *.appimage *.tar *.tar.* *.tgz *.txz *.zip *.rpm)",
                      root.t("All files") + " (*)"]
        onAccepted: root.backend.importUrl(selectedFile)
    }
    FolderDialog {
        id: folderDialog
        title: root.t("Import folder")
        onAccepted: root.backend.importUrl(selectedFolder)
    }

    // --- operation in progress ------------------------------------------------

    footer: QQC2.ToolBar {
        visible: root.backend.busy
        contentItem: RowLayout {
            spacing: Kirigami.Units.largeSpacing
            ColumnLayout {
                Layout.fillWidth: true
                QQC2.Label {
                    Layout.fillWidth: true
                    text: root.backend.work + " — " + root.backend.status
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                }
                QQC2.ProgressBar {
                    Layout.fillWidth: true
                    indeterminate: root.backend.progress < 0
                    value: Math.max(0, root.backend.progress)
                }
            }
            QQC2.Button {
                text: root.t("Cancel")
                icon.name: "dialog-cancel"
                onClicked: root.backend.cancel()
            }
        }
    }

    // --- pages ----------------------------------------------------------------

    Component {
        id: programsPage
        Kirigami.ScrollablePage {
            title: root.t("Programs")
            actions: [
                Kirigami.Action {
                    text: root.t("Import file")
                    icon.name: "document-import"
                    enabled: !root.backend.busy
                    onTriggered: fileDialog.open()
                },
                Kirigami.Action {
                    text: root.t("Search")
                    icon.name: "search"
                    onTriggered: root.pageStack.layers.push(searchPage)
                },
                Kirigami.Action {
                    text: root.t("Import folder")
                    icon.name: "folder-open"
                    enabled: !root.backend.busy
                    displayHint: Kirigami.DisplayHint.AlwaysHide
                    onTriggered: folderDialog.open()
                },
                Kirigami.Action {
                    text: root.t("Update all")
                    icon.name: "update-none"
                    enabled: !root.backend.busy && root.backend.programs.length > 0
                    displayHint: Kirigami.DisplayHint.AlwaysHide
                    onTriggered: root.backend.update()
                },
                Kirigami.Action {
                    text: root.t("System check")
                    icon.name: "tools-check-spelling"
                    displayHint: Kirigami.DisplayHint.AlwaysHide
                    onTriggered: textDialog.show(root.t("System check"), root.backend.check(), false)
                }
            ]
            header: Kirigami.InlineMessage {
                position: Kirigami.InlineMessage.Position.Header
                type: Kirigami.MessageType.Warning
                visible: root.backend.blocked()
                text: root.t("Something is missing to run x86 programs.")
                actions: Kirigami.Action {
                    text: root.t("Details")
                    onTriggered: textDialog.show(root.t("System check"), root.backend.check(), false)
                }
            }

            ListView {
                id: list
                model: root.backend.programs
                spacing: Kirigami.Units.smallSpacing

                Kirigami.PlaceholderMessage {
                    anchors.centerIn: parent
                    width: parent.width - Kirigami.Units.gridUnit * 4
                    visible: list.count === 0
                    icon.name: "armistizio"
                    text: root.t("No program yet")
                    explanation: root.t("Drop here a program for PC (.deb, AppImage, archive or folder), or search in the Arch Linux repositories.")
                }

                delegate: QQC2.ItemDelegate {
                    id: item
                    required property var modelData
                    readonly property bool active: modelData.state !== ""
                    width: ListView.view.width
                    onClicked: if (!active) root.backend.start(modelData.name)
                    Accessible.name: modelData.title

                    contentItem: RowLayout {
                        spacing: Kirigami.Units.largeSpacing
                        Kirigami.Icon {
                            source: item.modelData.icon
                            fallback: "application-x-executable"
                            Layout.preferredWidth: Kirigami.Units.iconSizes.large
                            Layout.preferredHeight: Kirigami.Units.iconSizes.large
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0
                            Kirigami.Heading {
                                Layout.fillWidth: true
                                level: 3
                                text: item.modelData.title
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                            }
                            QQC2.Label {
                                Layout.fillWidth: true
                                elide: Text.ElideRight
                                textFormat: Text.PlainText
                                color: item.active ? Kirigami.Theme.positiveTextColor : Kirigami.Theme.disabledTextColor
                                text: [item.modelData.state === "running" ? root.t("Running")
                                       : item.modelData.state === "starting" ? root.t("Starting") + " ..." : "",
                                       item.modelData.version,
                                       item.modelData.imported ? root.t("imported") : "",
                                       item.modelData.tested === "" ? root.t("not tested") : ""].filter(s => s).join(" · ")
                            }
                        }
                        QQC2.Button {
                            text: item.active ? root.t("Stop") : root.t("Start")
                            icon.name: item.active ? "media-playback-stop" : "media-playback-start"
                            onClicked: item.active ? root.backend.stop(item.modelData.name, false)
                                                   : root.backend.start(item.modelData.name)
                        }
                        QQC2.ToolButton {
                            icon.name: "overflow-menu"
                            Accessible.name: "Menu"
                            onClicked: menu.popup(this, 0, height)
                            QQC2.Menu {
                                id: menu
                                QQC2.MenuItem {
                                    text: root.t("Recipe")
                                    icon.name: "documentinfo"
                                    onTriggered: textDialog.show(item.modelData.title, root.backend.recipe(item.modelData.name), false)
                                }
                                QQC2.MenuItem {
                                    text: root.t("Log")
                                    icon.name: "text-x-log"
                                    onTriggered: textDialog.show(item.modelData.title, root.backend.log(item.modelData.name), true)
                                }
                                QQC2.MenuItem {
                                    text: root.t("Remove")
                                    icon.name: "edit-delete"
                                    enabled: !item.active && !root.backend.busy
                                    onTriggered: root.backend.remove(item.modelData.name)
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    Component {
        id: searchPage
        Kirigami.ScrollablePage {
            title: root.t("Search")
            header: QQC2.ToolBar {
                contentItem: Kirigami.SearchField {
                    placeholderText: root.t("Name or description, for example: editor")
                    autoAccept: false
                    enabled: !root.backend.busy
                    onAccepted: root.backend.search(text)
                    Component.onCompleted: forceActiveFocus()
                }
            }
            ListView {
                id: found
                model: root.backend.results
                delegate: QQC2.ItemDelegate {
                    id: result
                    required property var modelData
                    width: ListView.view.width
                    hoverEnabled: false
                    contentItem: RowLayout {
                        spacing: Kirigami.Units.largeSpacing
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0
                            Kirigami.Heading {
                                Layout.fillWidth: true
                                level: 4
                                text: result.modelData.name + "  " + result.modelData.version
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                            }
                            QQC2.Label {
                                Layout.fillWidth: true
                                text: result.modelData.text
                                textFormat: Text.PlainText
                                wrapMode: Text.Wrap
                                color: Kirigami.Theme.disabledTextColor
                            }
                        }
                        QQC2.Button {
                            text: result.modelData.installed ? root.t("Installed") : root.t("Install")
                            icon.name: "install"
                            enabled: !result.modelData.installed && !root.backend.busy
                            onClicked: root.backend.install(result.modelData.name)
                        }
                    }
                }
            }
        }
    }

    // --- drag and drop --------------------------------------------------------

    DropArea {
        id: drop
        anchors.fill: parent
        keys: ["text/uri-list"]
        onDropped: event => { if (event.hasUrls) { root.backend.importUrl(event.urls[0]); event.accept() } }
        Rectangle {
            anchors.fill: parent
            visible: drop.containsDrag
            color: Kirigami.Theme.highlightColor
            opacity: 0.2
        }
    }
}
