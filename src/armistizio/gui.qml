// SPDX-License-Identifier: GPL-3.0-or-later
import QtQml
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

    property int section: 0  // 0: installed programs, 1: install a program, 2: pacts, 3: settings
    function show(section_) {
        if (section_ === section)
            return
        section = section_
        pageStack.replace([programsPage, installPage, pactsPage, settingsPage][section])
    }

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
            // The error is what matters: outside the log, and alone without one.
            const at = success ? text.length : Math.max(0, ("\n" + text).lastIndexOf("\narmistizio: "))
            textDialog.show(root.t(success ? "Done" : "Something went wrong"),
                            success ? root.backend.work : text.slice(at).replace(/^armistizio: /, ""), false)
            textDialog.log = text.slice(0, at).trim()
        }
        function onInstalled() { root.show(0) }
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
        property string log  // shown as in a terminal
        readonly property string command: root.backend.commandIn(text)
        function show(title, text, isLog) {
            textDialog.title = title
            textDialog.text = isLog ? "" : text
            textDialog.log = isLog ? text : ""
            open()
        }
        preferredWidth: Kirigami.Units.gridUnit * (log !== "" ? 40 : 30)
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
        // Not a layout: its height would still be zero when the dialog opens.
        Item {
            implicitHeight: (textDialog.text !== "" ? plainLabel.implicitHeight : 0) + (logBox.visible_ ? logBox.height : 0)
                            + (textDialog.text !== "" && logBox.visible_ ? Kirigami.Units.largeSpacing : 0)
            Kirigami.SelectableLabel {
                id: plainLabel
                width: parent.width
                text: textDialog.text
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
            }
            Rectangle {
                id: logBox
                readonly property bool visible_: textDialog.log !== ""
                visible: visible_
                anchors.bottom: parent.bottom
                width: parent.width
                height: logLabel.implicitHeight + Kirigami.Units.largeSpacing * 2
                radius: Kirigami.Units.cornerRadius
                color: "#1b1e20"  // of a terminal, also with a light theme
                Kirigami.SelectableLabel {
                    id: logLabel
                    x: Kirigami.Units.largeSpacing
                    y: Kirigami.Units.largeSpacing
                    width: parent.width - 2 * x
                    text: textDialog.log
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    color: "#fcfcfc"
                    font.family: "monospace"
                }
            }
        }
    }

    FileDialog {
        id: fileDialog
        title: root.t("Choose a program for PC")
        nameFilters: [root.t("Programs for PC") + " (*.deb *.exe *.AppImage *.appimage *.tar *.tar.* *.tgz *.txz *.zip *.rpm)",
                      root.t("All files") + " (*)"]
        onAccepted: root.backend.importUrl(selectedFile)
    }
    FileDialog {
        id: insideDialog
        property string program: ""
        title: root.t("Choose the program to open")
        nameFilters: [root.t("Windows programs") + " (*.exe *.EXE)", root.t("All files") + " (*)"]
        onAccepted: root.backend.openFileInside(program, selectedFile)
    }
    FolderDialog {
        id: folderDialog
        title: root.t("Import folder")
        onAccepted: root.backend.importUrl(selectedFolder)
    }

    // --- operation in progress ------------------------------------------------

    footer: ColumnLayout {
        spacing: 0
        QQC2.ToolBar {
            Layout.fillWidth: true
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
        Kirigami.NavigationTabBar {
            Layout.fillWidth: true
            actions: [
                Kirigami.Action {
                    text: root.t("Installed programs")
                    icon.name: "view-list-details"
                    checked: root.section === 0
                    onTriggered: root.show(0)
                },
                Kirigami.Action {
                    text: root.t("Install a program")
                    icon.name: "list-add"
                    checked: root.section === 1
                    onTriggered: root.show(1)
                },
                Kirigami.Action {
                    text: root.t("Pacts")
                    icon.name: "document-sign"
                    checked: root.section === 2
                    onTriggered: root.show(2)
                },
                Kirigami.Action {
                    text: root.t("Settings")
                    icon.name: "settings-configure"
                    checked: root.section === 3
                    onTriggered: root.show(3)
                }
            ]
        }
    }

    // --- pages ----------------------------------------------------------------

    Component {
        id: programsPage
        Kirigami.ScrollablePage {
            id: programsView
            title: root.t("Installed programs")
            actions: [
                Kirigami.Action {
                    text: root.t("Reload list")
                    icon.name: "view-refresh"
                    shortcut: "F5"
                    enabled: !root.backend.busy
                    onTriggered: root.backend.reload()
                },
                Kirigami.Action {
                    text: root.t("Update all")
                    icon.name: "update-none"
                    enabled: !root.backend.busy && root.backend.programs.length > 0
                    onTriggered: root.backend.update()
                },
                Kirigami.Action {
                    text: root.t("System check")
                    icon.name: "tools-check-spelling"
                    displayHint: Kirigami.DisplayHint.AlwaysHide
                    onTriggered: textDialog.show(root.t("System check"), root.backend.check(), false)
                }
            ]
            readonly property var libraries: Array.from(root.backend.programs).filter(p => p.extra)
            readonly property var applications: Array.from(root.backend.programs).filter(p => !p.extra)
            header: ColumnLayout {
                spacing: 0
                Kirigami.InlineMessage {
                    Layout.fillWidth: true
                    position: Kirigami.InlineMessage.Position.Header
                    type: Kirigami.MessageType.Warning
                    visible: root.backend.blocked()
                    text: root.t("Something is missing to run x86 programs.")
                    actions: Kirigami.Action {
                        text: root.t("Details")
                        onTriggered: textDialog.show(root.t("System check"), root.backend.check(), false)
                    }
                }
                QQC2.TabBar {
                    id: kinds
                    Layout.fillWidth: true
                    QQC2.TabButton { text: root.t("All") }
                    QQC2.TabButton { text: root.t("Programs") + " (" + programsView.applications.length + ")" }
                    QQC2.TabButton { text: root.t("Libraries") + " (" + programsView.libraries.length + ")" }
                }
            }

            ListView {
                id: list
                model: [root.backend.programs, programsView.applications, programsView.libraries][kinds.currentIndex]
                spacing: Kirigami.Units.smallSpacing

                Kirigami.PlaceholderMessage {
                    anchors.centerIn: parent
                    width: parent.width - Kirigami.Units.gridUnit * 4
                    visible: list.count === 0
                    icon.name: "armistizio"
                    text: kinds.currentIndex === 2 ? root.t("No library added") : root.t("No program yet")
                    explanation: kinds.currentIndex === 2 ? root.t("Here are the packages without programs, such as codecs, that you add or that a program needs. The other libraries are managed by ARMistizio.") : ""
                    helpfulAction: Kirigami.Action {
                        text: root.t("Install a program")
                        icon.name: "list-add"
                        onTriggered: root.show(1)
                    }
                }

                delegate: QQC2.ItemDelegate {
                    id: item
                    required property var modelData
                    readonly property bool active: modelData.state !== ""
                    width: ListView.view.width
                    onClicked: if (!active && !modelData.extra) root.backend.start(modelData.name)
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
                                       item.modelData.extra ? item.modelData.use : "",
                                       item.modelData.tested === "" ? root.t("not tested") : ""].filter(s => s).join(" · ")
                            }
                        }
                        QQC2.Button {
                            visible: !item.modelData.extra
                            text: item.active ? root.t("Stop") : root.t("Start")
                            icon.name: item.active ? "media-playback-stop" : "media-playback-start"
                            onClicked: item.active ? root.backend.stop(item.modelData.name, false)
                                                   : root.backend.start(item.modelData.name)
                        }
                        QQC2.Button {
                            visible: item.modelData.extra
                            enabled: !root.backend.busy
                            text: root.t("Remove")
                            icon.name: "edit-delete"
                            onClicked: root.backend.remove(item.modelData.name)
                        }
                        QQC2.ToolButton {
                            visible: !item.modelData.extra
                            icon.name: "overflow-menu"
                            objectName: "menu-" + item.modelData.name
                            Accessible.name: "Menu"
                            onClicked: menu.popup(this, 0, height)
                            QQC2.Menu {
                                id: menu
                                QQC2.MenuItem {
                                    text: root.t("Pact")
                                    icon.name: "documentinfo"
                                    onTriggered: textDialog.show(item.modelData.title, root.backend.pact(item.modelData.name), false)
                                }
                                QQC2.MenuItem {
                                    text: root.t("Log")
                                    icon.name: "text-x-log"
                                    onTriggered: textDialog.show(item.modelData.title, root.backend.log(item.modelData.name), true)
                                }
                                QQC2.MenuItem {
                                    text: root.t("Open a program in this environment")
                                    icon.name: "document-open"
                                    visible: item.modelData.windows
                                    height: visible ? implicitHeight : 0
                                    enabled: !item.active && !root.backend.busy
                                    onTriggered: { insideDialog.program = item.modelData.name; insideDialog.open() }
                                }
                                Instantiator {  // those opened before
                                    model: item.modelData.tools
                                    delegate: QQC2.MenuItem {
                                        required property var modelData
                                        text: root.t("Open {file}").replace("{file}", modelData.title)
                                        icon.name: "system-run"
                                        enabled: !item.active && !root.backend.busy
                                        onTriggered: root.backend.openInside(item.modelData.name, modelData.path)
                                    }
                                    onObjectAdded: (index, object) => menu.insertItem(3 + index, object)
                                    onObjectRemoved: (index, object) => menu.removeItem(object)
                                }
                                QQC2.MenuItem {
                                    text: root.t("Go back to the copy")
                                    icon.name: "edit-undo"
                                    visible: item.modelData.copied
                                    height: visible ? implicitHeight : 0
                                    enabled: !item.active && !root.backend.busy
                                    onTriggered: root.backend.undoCopy(item.modelData.name)
                                }
                                QQC2.MenuItem {
                                    text: root.t("Delete the copy")
                                    icon.name: "edit-clear-all"
                                    visible: item.modelData.copied
                                    height: visible ? implicitHeight : 0
                                    enabled: !item.active && !root.backend.busy
                                    onTriggered: root.backend.dropCopy(item.modelData.name)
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
        id: installPage
        Kirigami.ScrollablePage {
            title: root.t("Install a program")
            ListView {
                id: found
                model: root.backend.results
                header: Item {
                    width: ListView.view.width
                    height: sources.implicitHeight + Kirigami.Units.largeSpacing * 2

                    ColumnLayout {
                        id: sources
                        anchors { fill: parent; margins: Kirigami.Units.largeSpacing }
                        spacing: Kirigami.Units.largeSpacing

                        Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: dropContent.implicitHeight + Kirigami.Units.gridUnit * 2
                            radius: Kirigami.Units.cornerRadius
                            color: drop.containsDrag ? Kirigami.Theme.highlightColor : Kirigami.Theme.alternateBackgroundColor
                            border.color: drop.containsDrag ? Kirigami.Theme.highlightColor : Kirigami.Theme.disabledTextColor

                            ColumnLayout {
                                id: dropContent
                                anchors.centerIn: parent
                                width: parent.width - Kirigami.Units.gridUnit * 2
                                spacing: Kirigami.Units.largeSpacing
                                Kirigami.Icon {
                                    Layout.alignment: Qt.AlignHCenter
                                    implicitWidth: Kirigami.Units.iconSizes.large
                                    implicitHeight: Kirigami.Units.iconSizes.large
                                    source: "document-import"
                                }
                                Kirigami.Heading {
                                    Layout.fillWidth: true
                                    level: 3
                                    horizontalAlignment: Text.AlignHCenter
                                    wrapMode: Text.Wrap
                                    text: root.t("Drop a program for PC here")
                                }
                                QQC2.Label {
                                    Layout.fillWidth: true
                                    horizontalAlignment: Text.AlignHCenter
                                    wrapMode: Text.Wrap
                                    color: Kirigami.Theme.disabledTextColor
                                    text: root.t(".deb, AppImage, archive (tar, zip), folder or Windows installer (.exe)")
                                }
                                RowLayout {
                                    Layout.alignment: Qt.AlignHCenter
                                    QQC2.Button {
                                        text: root.t("Choose file")
                                        icon.name: "document-open"
                                        enabled: !root.backend.busy
                                        onClicked: fileDialog.open()
                                    }
                                    QQC2.Button {
                                        text: root.t("Choose folder")
                                        icon.name: "folder-open"
                                        enabled: !root.backend.busy
                                        onClicked: folderDialog.open()
                                    }
                                }
                            }
                        }

                        Kirigami.Heading { level: 4; text: root.t("Or write its path") }
                        RowLayout {
                            Layout.fillWidth: true
                            QQC2.TextField {
                                id: pathField
                                objectName: "pathField"
                                Layout.fillWidth: true
                                placeholderText: "~/Scaricati/programma.AppImage"
                                inputMethodHints: Qt.ImhNoAutoUppercase | Qt.ImhNoPredictiveText
                                onAccepted: if (pathButton.enabled) pathButton.clicked()
                            }
                            QQC2.Button {
                                id: pathButton
                                text: root.t("Install from path")
                                icon.name: "install"
                                enabled: !root.backend.busy && pathField.text.trim() !== ""
                                onClicked: root.backend.importPath(pathField.text)
                            }
                        }

                        Kirigami.Heading { level: 4; text: root.t("Or search in the Arch Linux repositories") }
                        Kirigami.SearchField {
                            Layout.fillWidth: true
                            placeholderText: root.t("Name or description, for example: editor")
                            autoAccept: false
                            enabled: !root.backend.busy
                            onAccepted: root.backend.search(text)
                        }
                    }
                }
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

    Component {
        id: pactsPage
        Kirigami.ScrollablePage {
            id: pactsView
            title: root.t("Pacts")
            property string tag  // only the pacts with it; empty: all
            property string words
            readonly property var all: Array.from(root.backend.pacts)
            readonly property var tags: Array.from(new Set(all.reduce((found, p) => found.concat([p.runner], Array.from(p.tags)), []))).filter(t => t).sort()
            header: QQC2.ToolBar {
                contentItem: ColumnLayout {
                    spacing: Kirigami.Units.smallSpacing
                    Kirigami.SearchField {
                        Layout.fillWidth: true
                        placeholderText: root.t("Search in the pacts")
                        onTextChanged: pactsView.words = text.toLowerCase()
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: Kirigami.Units.smallSpacing
                        Repeater {
                            model: pactsView.tags
                            Kirigami.Chip {
                                required property string modelData
                                text: modelData
                                closable: false
                                checkable: true
                                checked: pactsView.tag === modelData
                                onClicked: pactsView.tag = pactsView.tag === modelData ? "" : modelData
                            }
                        }
                    }
                }
            }
            ListView {
                id: pactList
                model: pactsView.all.filter(p => (pactsView.tag === "" || p.runner === pactsView.tag || Array.from(p.tags).includes(pactsView.tag))
                    && (p.name + " " + p.about + " " + Array.from(p.tags).join(" ") + " " + p.toml).toLowerCase().includes(pactsView.words))
                Kirigami.PlaceholderMessage {
                    anchors.centerIn: parent
                    width: parent.width - Kirigami.Units.gridUnit * 4
                    visible: pactList.count === 0
                    text: root.t("Nothing found.")
                }
                delegate: Column {
                    id: pact
                    required property var modelData
                    required property int index
                    width: ListView.view.width
                    // The sections of ListView do not work with a list of objects.
                    Kirigami.ListSectionHeader {
                        width: parent.width
                        visible: pact.index === 0 || pactList.model[pact.index - 1].section !== pact.modelData.section
                        text: pact.modelData.section
                    }
                    QQC2.ItemDelegate {
                        width: parent.width
                        Accessible.name: pact.modelData.name
                        onClicked: {
                            textDialog.show(pact.modelData.name, pact.modelData.text, false)
                            textDialog.log = pact.modelData.toml
                        }
                        contentItem: GridLayout {
                            columns: pact.width > Kirigami.Units.gridUnit * 32 ? 2 : 1
                            columnSpacing: Kirigami.Units.largeSpacing
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 0
                                Kirigami.Heading {
                                    Layout.fillWidth: true
                                    level: 4
                                    text: pact.modelData.name + (pact.modelData.installed ? "  ·  " + root.t("Installed") : "")
                                    textFormat: Text.PlainText
                                    elide: Text.ElideRight
                                }
                                QQC2.Label {
                                    Layout.fillWidth: true
                                    text: pact.modelData.about
                                    textFormat: Text.PlainText
                                    wrapMode: Text.Wrap
                                    color: Kirigami.Theme.disabledTextColor
                                }
                            }
                            Row {
                                spacing: Kirigami.Units.smallSpacing
                                visible: pact.modelData.kind === "program"
                                Repeater {
                                    model: [pact.modelData.runner].concat(Array.from(pact.modelData.tags))
                                    Kirigami.Chip {
                                        required property string modelData
                                        text: modelData
                                        closable: false
                                        checkable: false
                                        onClicked: pactsView.tag = modelData
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    Component {
        id: settingsPage
        Kirigami.ScrollablePage {
            title: root.t("Settings")
            ListView {
                model: root.backend.runners
                spacing: Kirigami.Units.smallSpacing
                header: Kirigami.Heading {
                    level: 3
                    padding: Kirigami.Units.largeSpacing
                    text: root.t("What runs the programs (runners)")
                }
                footer: ColumnLayout {
                    width: ListView.view.width
                    spacing: 0
                    Kirigami.Heading {
                        level: 3
                        padding: Kirigami.Units.largeSpacing
                        text: root.t("Windows programs")
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Layout.margins: Kirigami.Units.largeSpacing
                        spacing: Kirigami.Units.largeSpacing
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0
                            Kirigami.Heading {
                                Layout.fillWidth: true
                                level: 4
                                text: root.t("Size of texts and windows")
                                elide: Text.ElideRight
                            }
                            QQC2.Label {
                                Layout.fillWidth: true
                                text: root.t("Used from the next start of each program. Games choose their own size.")
                                wrapMode: Text.Wrap
                                color: Kirigami.Theme.disabledTextColor
                            }
                        }
                        QQC2.ComboBox {
                            objectName: "scale"
                            Accessible.name: root.t("Size of texts and windows")
                            model: root.backend.scales
                            Component.onCompleted: currentIndex = root.backend.scale
                            onActivated: index => root.backend.setScale(index)
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Layout.margins: Kirigami.Units.largeSpacing
                        spacing: Kirigami.Units.largeSpacing
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0
                            Kirigami.Heading {
                                Layout.fillWidth: true
                                level: 4
                                text: root.t("Copy before opening a program in an environment")
                                elide: Text.ElideRight
                            }
                            QQC2.Label {
                                Layout.fillWidth: true
                                text: root.t("Lets you undo what patches and editors change, but takes as much space as the game.")
                                wrapMode: Text.Wrap
                                color: Kirigami.Theme.disabledTextColor
                            }
                        }
                        QQC2.Switch {
                            objectName: "copyFirst"
                            Accessible.name: root.t("Copy before opening a program in an environment")
                            checked: root.backend.copyFirst
                            onToggled: root.backend.setCopyFirst(checked)
                        }
                    }
                }
                delegate: QQC2.ItemDelegate {
                    id: runner
                    required property var modelData
                    width: ListView.view.width
                    hoverEnabled: false
                    contentItem: RowLayout {
                        spacing: Kirigami.Units.largeSpacing
                        Kirigami.Icon {
                            source: runner.modelData.installed ? "dialog-ok-apply" : "download"
                            Layout.preferredWidth: Kirigami.Units.iconSizes.medium
                            Layout.preferredHeight: Kirigami.Units.iconSizes.medium
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0
                            Kirigami.Heading {
                                Layout.fillWidth: true
                                level: 4
                                text: runner.modelData.title
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                            }
                            QQC2.Label {
                                Layout.fillWidth: true
                                text: runner.modelData.text
                                textFormat: Text.PlainText
                                wrapMode: Text.Wrap
                                color: Kirigami.Theme.disabledTextColor
                            }
                        }
                        QQC2.Button {
                            visible: runner.modelData.action !== ""
                            enabled: !root.backend.busy
                            text: runner.modelData.action === "remove" ? root.t("Remove") : root.t("Install")
                            icon.name: runner.modelData.action === "remove" ? "edit-delete" : "install"
                            onClicked: runner.modelData.action === "remove" ? root.backend.removeRunner(runner.modelData.id)
                                                                            : root.backend.installRunner(runner.modelData.title)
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
        keys: ["text/uri-list", "application/x-kde4-urilist"]
        onDropped: event => {
            // The list of files may be empty: see importDropped.
            const lists = Array.from(event.urls, url => String(url))
            for (const format of ["application/x-kde4-urilist", "text/uri-list", "text/plain"])
                if (event.formats.includes(format))
                    lists.push(event.getDataAsString(format))
            event.accept(Qt.CopyAction)
            root.backend.importDropped(lists)
        }
        Rectangle {
            anchors.fill: parent
            visible: drop.containsDrag
            color: Kirigami.Theme.highlightColor
            opacity: 0.2
        }
    }
}
