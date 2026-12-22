pragma ComponentBehavior: Bound
import QtQuick
import QtCore
import org.kde.layershell 1.0 as LayerShell

Window {
    id: win
    visible: true
    color: "transparent"
    flags: Qt.FramelessWindowHint

    LayerShell.Window.layer: LayerShell.Window.LayerOverlay
    LayerShell.Window.anchors: LayerShell.Window.AnchorTop
                             | LayerShell.Window.AnchorBottom
                             | LayerShell.Window.AnchorLeft
                             | LayerShell.Window.AnchorRight
    LayerShell.Window.keyboardInteractivity: LayerShell.Window.KeyboardInteractivityExclusive
    LayerShell.Window.exclusionZone: -1
    LayerShell.Window.scope: "wallswitch-omarchy-carousel"

    // Payload loaded from ~/.cache/wallswitch/payload.json
    property var payload: ({})
    property string mode: "sets" // "sets" or "wallpapers"
    property string activeSet: ""
    property string activeWallpaper: ""
    property bool asciiMode: false
    property int transitionStyle: 0 // index into transitionStyles
    property var transitionStyles: []
    property var setsList: []
    property var wallpapersBySet: ({})

    // Live Material You palette from KDE
    property color dimColor: "#14171d"
    property color foreground: "#e8ecf5"
    property color mutedFg: "#9aa3b5"
    property color selectedBorder: "#b1c4ea"
    property color unselectedBorder: "#55b1c4ea"
    property color accentFg: "#172033"

    // Active filtered list & selection
    property var rawItems: []
    property var matchingIndices: []
    property int selectedIndex: 0
    property string filterText: ""
    property bool layoutSettled: false

    // Responsive Omarchy Quattro proportions (base: 768x475, slice 108x432, spacing -30, skew 28)
    readonly property real uiScale: Math.min(1.0, Math.min(Math.max(800, win.width) / 1600.0, Math.max(600, win.height) / 900.0))
    readonly property int expandedWidth: Math.round(768 * uiScale)
    readonly property int expandedHeight: Math.round(475 * uiScale)
    readonly property int sliceWidth: Math.round(108 * uiScale)
    readonly property int sliceHeight: Math.round(432 * uiScale)
    readonly property int sliceSpacing: -Math.round(30 * uiScale)
    readonly property int skewOffset: Math.round(28 * uiScale)
    readonly property int itemStep: sliceWidth + sliceSpacing
    readonly property int previewRadius: Math.max(2, Math.min(8, Math.ceil((win.width - expandedWidth) / (2 * Math.max(1, itemStep))) + 1))

    function sendCmd(obj) {
        console.log("WS_CMD:" + JSON.stringify(obj))
    }

    function loadPayload() {
        var cacheRoot = String(StandardPaths.writableLocation(StandardPaths.GenericCacheLocation))
        var url = cacheRoot + "/wallswitch/payload.json"
        var xhr = new XMLHttpRequest()
        xhr.open("GET", url, false)
        xhr.send()
        if (!xhr.responseText) {
            Qt.quit()
            return
        }
        try {
            var data = JSON.parse(xhr.responseText)
            payload = data
            var pal = data.palette || {}
            if (pal.bg) dimColor = pal.bg
            if (pal.fg) foreground = pal.fg
            if (pal.fg_muted) mutedFg = pal.fg_muted
            if (pal.accent) {
                selectedBorder = pal.accent
                unselectedBorder = Qt.rgba(selectedBorder.r, selectedBorder.g, selectedBorder.b, 0.35)
            }
            if (pal.accent_fg) accentFg = pal.accent_fg

            setsList = data.sets || []
            wallpapersBySet = data.wallpapersBySet || ({})
            activeSet = data.currentSet || ""
            activeWallpaper = data.currentWallpaper || ""
            asciiMode = !!data.asciiMode
            transitionStyles = data.transitionStyles || []
            transitionStyle = data.transitionStyle || 0

            enterMode(data.mode || "sets", activeSet)
        } catch (e) {
            console.log("WS_ERR:" + e)
            Qt.quit()
        }
    }

    function enterMode(newMode, setName) {
        layoutSettled = false
        filterText = ""
        mode = newMode
        if (setName !== undefined && setName !== "") {
            activeSet = setName
        }

        if (mode === "sets") {
            rawItems = setsList
            rebuildMatches(activeSet)
        } else {
            // Ensure we have a valid set name
            if (!activeSet && setsList.length > 0) {
                for (var i = 0; i < setsList.length; i++) {
                    if (!setsList[i].isEmpty) {
                        activeSet = setsList[i].name
                        break
                    }
                }
                if (!activeSet) activeSet = setsList[0].name
            }
            rawItems = wallpapersBySet[activeSet] || []
            rebuildMatches(activeWallpaper)
        }

        Qt.callLater(function() {
            layoutSettled = true
            carousel.forceActiveFocus()
        })
    }

    function itemMatchesQuery(item, q) {
        if (!q) return true
        var needle = q.toLowerCase()
        var hay = ((item.title || "") + " " + (item.name || "") + " " + (item.filename || "")).toLowerCase()
        return hay.indexOf(needle) !== -1
    }

    function rebuildMatches(preferKey) {
        var matches = []
        for (var i = 0; i < rawItems.length; i++) {
            if (itemMatchesQuery(rawItems[i], filterText)) {
                matches.push(i)
            }
        }
        matchingIndices = matches

        if (matches.length === 0) {
            selectedIndex = -1
            return
        }

        if (preferKey) {
            for (var j = 0; j < matches.length; j++) {
                var idx = matches[j]
                var it = rawItems[idx]
                if ((mode === "sets" && it.name === preferKey) ||
                    (mode === "wallpapers" && it.filePath === preferKey)) {
                    selectedIndex = idx
                    return
                }
            }
        }

        if (matches.indexOf(selectedIndex) === -1) {
            selectedIndex = matches[0]
        }
    }

    function currentItem() {
        if (selectedIndex < 0 || selectedIndex >= rawItems.length) return null
        return rawItems[selectedIndex]
    }

    function currentMatchPos() {
        return matchingIndices.indexOf(selectedIndex)
    }

    function stepSelection(delta) {
        if (matchingIndices.length === 0) return
        var pos = currentMatchPos()
        if (pos < 0) pos = 0
        var nextPos = (pos + delta + matchingIndices.length) % matchingIndices.length
        selectedIndex = matchingIndices[nextPos]
    }

    function selectByRawIndex(rawIdx) {
        if (matchingIndices.indexOf(rawIdx) !== -1) {
            selectedIndex = rawIdx
        }
    }

    function updateFilter(nextText) {
        filterText = nextText
        rebuildMatches("")
    }

    function applySelected() {
        var item = currentItem()
        if (!item) return

        if (mode === "sets") {
            if (item.isEmpty) {
                sendCmd({ action: "open_folder", set: item.name })
                Qt.quit()
                return
            }
            sendCmd({ action: "select_set", set: item.name })
            Qt.quit()
        } else {
            sendCmd({ action: "apply_wallpaper", path: item.filePath, set: item.setName })
            Qt.quit()
        }
    }

    function previewSelected() {
        var item = currentItem()
        if (!item) return
        if (mode === "wallpapers") {
            activeWallpaper = item.filePath
            sendCmd({ action: "preview_wallpaper", path: item.filePath, set: item.setName })
        } else if (!item.isEmpty) {
            // In Sets mode, Space drills straight into that set's wallpapers
            enterMode("wallpapers", item.name)
        }
    }

    function openSelectedFolder() {
        var item = currentItem()
        var targetSet = mode === "sets" ? (item ? item.name : activeSet) : activeSet
        sendCmd({ action: "open_folder", set: targetSet })
        Qt.quit()
    }

    function toggleAscii() {
        asciiMode = !asciiMode
        sendCmd({ action: "toggle_ascii" })
    }

    function nextTransitionStyle() {
        if (transitionStyles.length === 0) return
        transitionStyle = (transitionStyle + 1) % transitionStyles.length
        sendCmd({ action: "set_transition_style", style: transitionStyles[transitionStyle].name })
    }

    function titleCase(str) {
        if (!str) return ""
        return str.replace(/[_-]+/g, " ").replace(/\b\w/g, function(c) { return c.toUpperCase() })
    }

    Component.onCompleted: {
        loadPayload()
    }

    // Subtle full-screen dark vignette (click outside carousel to close, just like Omarchy)
    Rectangle {
        anchors.fill: parent
        color: Qt.rgba(win.dimColor.r, win.dimColor.g, win.dimColor.b, 0.28)
        MouseArea {
            anchors.fill: parent
            onClicked: Qt.quit()
        }
    }

    // Wheel anywhere on screen steps carousel
    WheelHandler {
        id: wheelHandler
        property int accum: 0
        onWheel: function(event) {
            var d = event.angleDelta.y !== 0 ? event.angleDelta.y : event.angleDelta.x
            accum += d
            if (accum >= 120) {
                win.stepSelection(-1)
                accum = 0
            } else if (accum <= -120) {
                win.stepSelection(1)
                accum = 0
            }
        }
    }

    // Top compact context badge (Mode + Active Set + ASCII badge)
    Row {
        id: topBar
        anchors.bottom: carousel.top
        anchors.bottomMargin: 18
        anchors.horizontalCenter: parent.horizontalCenter
        spacing: 8
        z: 200

        Rectangle {
            radius: 999
            color: Qt.rgba(win.dimColor.r, win.dimColor.g, win.dimColor.b, 0.84)
            border.width: 1
            border.color: Qt.rgba(win.selectedBorder.r, win.selectedBorder.g, win.selectedBorder.b, 0.45)
            height: 30
            width: modeBadgeText.implicitWidth + 24

            Text {
                id: modeBadgeText
                anchors.centerIn: parent
                text: {
                    if (win.mode === "sets") {
                        var sc = win.matchingIndices.length
                        var sp = win.currentMatchPos() + 1
                        return sc > 0 ? ("SETS  ·  " + sp + " / " + sc) : "SETS"
                    }
                    var wc = win.matchingIndices.length
                    var wp = win.currentMatchPos() + 1
                    var sTitle = win.titleCase(win.activeSet)
                    return wc > 0 ? (sTitle + "  ·  " + wp + " / " + wc) : sTitle
                }
                color: win.foreground
                font.pixelSize: 12
                font.weight: Font.Bold
                font.letterSpacing: 0.8
            }
        }

        Rectangle {
            id: asciiBadge
            radius: 999
            color: win.asciiMode ? win.selectedBorder : Qt.rgba(win.dimColor.r, win.dimColor.g, win.dimColor.b, 0.80)
            border.width: 1
            border.color: win.asciiMode ? win.selectedBorder : Qt.rgba(win.foreground.r, win.foreground.g, win.foreground.b, 0.25)
            height: 30
            width: asciiBadgeText.implicitWidth + 20

            Text {
                id: asciiBadgeText
                anchors.centerIn: parent
                text: win.asciiMode ? "ASCII: ON" : "ASCII: OFF"
                color: win.asciiMode ? win.accentFg : win.mutedFg
                font.pixelSize: 12
                font.weight: Font.Bold
                font.letterSpacing: 0.6
            }

            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: win.toggleAscii()
            }
        }

        Rectangle {
            id: fxBadge
            radius: 999
            color: Qt.rgba(win.dimColor.r, win.dimColor.g, win.dimColor.b, 0.80)
            border.width: 1
            border.color: Qt.rgba(win.selectedBorder.r, win.selectedBorder.g, win.selectedBorder.b, 0.40)
            height: 30
            width: 190 // fits every name, so it stays under the pointer while clicking through them

            Text {
                id: fxBadgeText
                anchors.centerIn: parent
                text: "FX: " + (win.transitionStyles[win.transitionStyle]?.label ?? "")
                color: win.foreground
                font.pixelSize: 12
                font.weight: Font.Bold
                font.letterSpacing: 0.4
            }

            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: win.nextTransitionStyle()
            }
        }
    }

    // Main Omarchy Skewed Parallelogram Slice Carousel
    Item {
        id: carousel
        anchors.centerIn: parent
        anchors.verticalCenterOffset: -10
        width: win.width
        height: win.expandedHeight
        focus: true
        clip: false

        readonly property real previewX: (width - win.expandedWidth) / 2

        Keys.priority: Keys.BeforeItem
        Keys.onPressed: function(event) {
            var alt = !!(event.modifiers & Qt.AltModifier)
            var ctrl = !!(event.modifiers & Qt.ControlModifier)
            var shift = !!(event.modifiers & Qt.ShiftModifier)
            var meta = !!(event.modifiers & Qt.MetaModifier)

            if (event.key === Qt.Key_Escape) {
                if (win.filterText.length > 0) {
                    win.updateFilter("")
                } else {
                    Qt.quit()
                }
                event.accepted = true
                return
            }

            if (alt && event.key === Qt.Key_A) {
                win.toggleAscii()
                event.accepted = true
                return
            }

            if (alt && event.key === Qt.Key_T) {
                win.nextTransitionStyle()
                event.accepted = true
                return
            }

            if (ctrl && event.key === Qt.Key_O) {
                win.openSelectedFolder()
                event.accepted = true
                return
            }

            if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
                if (win.matchingIndices.length === 0 && win.mode === "wallpapers") {
                    win.openSelectedFolder()
                } else {
                    win.applySelected()
                }
                event.accepted = true
                return
            }

            if (event.key === Qt.Key_Space && !win.filterText) {
                win.previewSelected()
                event.accepted = true
                return
            }

            if (event.key === Qt.Key_Left || (event.key === Qt.Key_Tab && shift) || event.key === Qt.Key_Backtab) {
                win.stepSelection(-1)
                event.accepted = true
                return
            }

            if (event.key === Qt.Key_Right || event.key === Qt.Key_Tab) {
                win.stepSelection(1)
                event.accepted = true
                return
            }

            // Down drills from Sets -> selected Set's Wallpapers
            if (event.key === Qt.Key_Down && win.mode === "sets") {
                var cur = win.currentItem()
                if (cur) {
                    win.enterMode("wallpapers", cur.name)
                }
                event.accepted = true
                return
            }

            // Up jumps from Wallpapers -> Sets carousel
            if (event.key === Qt.Key_Up && win.mode === "wallpapers") {
                win.enterMode("sets", win.activeSet)
                event.accepted = true
                return
            }

            if (event.key === Qt.Key_Backspace) {
                if (win.filterText.length > 0) {
                    win.updateFilter(win.filterText.slice(0, -1))
                }
                event.accepted = true
                return
            }

            if (!ctrl && !alt && !meta && event.text && event.text.length === 1) {
                var code = event.text.charCodeAt(0)
                if (code >= 32 && code !== 127) {
                    win.updateFilter(win.filterText + event.text)
                    event.accepted = true
                    return
                }
            }
        }

        // Empty state card (e.g. empty set or no search matches)
        Item {
            visible: win.matchingIndices.length === 0
            width: win.expandedWidth
            height: win.expandedHeight
            anchors.centerIn: parent

            ShaderEffect {
                anchors.fill: parent
                blending: true
                property color dimColor: win.dimColor
                property color borderColor: win.selectedBorder
                property size itemSize: Qt.size(width, height)
                property size imgSize: Qt.size(0, 0)
                property real skewOffset: Math.abs(win.skewOffset)
                property real borderWidth: 2
                property real dimAlpha: 0
                property real bgAlpha: 0.88
                property real imgOpacity: 0
                property var img: null
                fragmentShader: "slice_card.frag.qsb"
            }

            Column {
                anchors.centerIn: parent
                spacing: 10

                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: win.filterText
                          ? ("No matches for \"" + win.filterText + "\"")
                          : ("Set \"" + win.titleCase(win.activeSet) + "\" is empty")
                    color: win.foreground
                    font.pixelSize: 22
                    font.weight: Font.DemiBold
                }

                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: win.filterText
                          ? "Press Backspace or Esc to clear filter"
                          : "Press Enter to open folder in Dolphin, or Up to pick another set"
                    color: win.mutedFg
                    font.pixelSize: 13
                }
            }

            MouseArea {
                anchors.fill: parent
                onClicked: if (!win.filterText) win.openSelectedFolder()
            }
        }

        // Parallelogram slice cards
        Repeater {
            id: cardRepeater
            model: win.matchingIndices

            delegate: Item {
                id: slice
                required property int index
                required property int modelData

                readonly property var itemData: win.rawItems[modelData]
                readonly property bool selected: modelData === win.selectedIndex
                readonly property int selectedPos: win.currentMatchPos()
                readonly property int relIndex: index - selectedPos
                readonly property bool inWindow: Math.abs(relIndex) <= win.previewRadius

                visible: inWindow && !!itemData
                width: selected ? win.expandedWidth : win.sliceWidth
                height: selected ? win.expandedHeight : win.sliceHeight
                y: selected ? 0 : (win.expandedHeight - win.sliceHeight) / 2
                x: {
                    if (selected) return carousel.previewX
                    if (relIndex < 0) return carousel.previewX + relIndex * win.itemStep
                    return carousel.previewX + win.expandedWidth + win.sliceSpacing + (relIndex - 1) * win.itemStep
                }
                z: selected ? 100 : (50 - Math.min(Math.abs(relIndex), 45))

                readonly property real skAbs: Math.abs(win.skewOffset)
                property real dimAlpha: slice.selected ? 0.0 : 0.44
                property real imgOpacity: previewImg.status === Image.Ready ? 1.0 : 0.0

                Behavior on x { enabled: win.layoutSettled; NumberAnimation { duration: 170; easing.type: Easing.OutCubic } }
                Behavior on width { enabled: win.layoutSettled; NumberAnimation { duration: 170; easing.type: Easing.OutCubic } }
                Behavior on height { enabled: win.layoutSettled; NumberAnimation { duration: 170; easing.type: Easing.OutCubic } }
                Behavior on y { enabled: win.layoutSettled; NumberAnimation { duration: 170; easing.type: Easing.OutCubic } }
                Behavior on dimAlpha { enabled: win.layoutSettled; NumberAnimation { duration: 160 } }
                Behavior on imgOpacity { NumberAnimation { duration: 110 } }

                // Decoded directly as a QSGTextureProvider (zero offscreen FBOs).
                Image {
                    id: previewImg
                    visible: false
                    source: (slice.visible && slice.itemData && slice.itemData.thumbUrl) ? slice.itemData.thumbUrl : ""
                    sourceSize.width: Math.ceil(win.expandedWidth * Screen.devicePixelRatio)
                    sourceSize.height: Math.ceil(win.expandedHeight * Screen.devicePixelRatio)
                    asynchronous: true
                    cache: false
                    smooth: true
                }

                // Single-pass skewed parallelogram image + dim overlay + AA border (zero FBOs, zero MultiEffect/Shape).
                ShaderEffect {
                    anchors.fill: parent
                    blending: true
                    property color dimColor: win.dimColor
                    property color borderColor: slice.selected ? win.selectedBorder : win.unselectedBorder
                    property size itemSize: Qt.size(width, height)
                    property size imgSize: previewImg.status === Image.Ready
                                           ? Qt.size(previewImg.implicitWidth, previewImg.implicitHeight)
                                           : Qt.size(0, 0)
                    property real skewOffset: slice.skAbs
                    property real borderWidth: slice.selected ? 3 : 1
                    property real dimAlpha: slice.dimAlpha
                    property real bgAlpha: 1.0
                    property real imgOpacity: slice.imgOpacity
                    property var img: previewImg
                    fragmentShader: "slice_card.frag.qsb"
                }

                // Empty set card placeholder graphic
                Column {
                    visible: !!(slice.itemData && slice.itemData.isEmpty)
                    anchors.centerIn: parent
                    spacing: 8

                    Text {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: slice.selected ? "EMPTY SET" : "+"
                        color: win.selectedBorder
                        font.pixelSize: slice.selected ? 22 : 24
                        font.weight: Font.Bold
                        font.letterSpacing: 2
                    }

                    Text {
                        visible: slice.selected
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: "Press Enter to open folder & drop wallpapers inside"
                        color: win.mutedFg
                        font.pixelSize: 13
                    }
                }

                // Video indicator pill on selected card
                Rectangle {
                    visible: slice.selected && !!(slice.itemData && slice.itemData.mediaType === "video")
                    anchors.top: parent.top
                    anchors.right: parent.right
                    anchors.topMargin: 14
                    anchors.rightMargin: 20
                    radius: 6
                    height: 24
                    width: vidText.implicitWidth + 16
                    color: Qt.rgba(0.05, 0.06, 0.08, 0.80)
                    border.width: 1
                    border.color: Qt.rgba(1, 1, 1, 0.22)

                    Text {
                        id: vidText
                        anchors.centerIn: parent
                        text: "▶ VIDEO"
                        color: "#ffffff"
                        font.pixelSize: 11
                        font.weight: Font.Bold
                        font.letterSpacing: 0.6
                    }
                }

                // Current active wallpaper/set badge on top-left of selected card
                Rectangle {
                    visible: slice.selected && !!slice.itemData && (
                        (win.mode === "sets" && slice.itemData.name === win.activeSet) ||
                        (win.mode === "wallpapers" && slice.itemData.filePath === win.activeWallpaper)
                    )
                    anchors.top: parent.top
                    anchors.left: parent.left
                    anchors.topMargin: 14
                    anchors.leftMargin: win.skewOffset + 14
                    radius: 6
                    height: 24
                    width: actText.implicitWidth + 16
                    color: win.selectedBorder

                    Text {
                        id: actText
                        anchors.centerIn: parent
                        text: "ACTIVE"
                        color: win.accentFg
                        font.pixelSize: 11
                        font.weight: Font.ExtraBold
                        font.letterSpacing: 0.6
                    }
                }

                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        if (slice.selected) {
                            win.applySelected()
                        } else {
                            win.selectByRawIndex(slice.modelData)
                        }
                    }
                }
            }
        }
    }

    // Bold Omarchy label below carousel
    Text {
        id: selectedLabel
        anchors.top: carousel.bottom
        anchors.topMargin: 16
        anchors.horizontalCenter: parent.horizontalCenter
        width: win.expandedWidth
        text: {
            var item = win.currentItem()
            if (!item) return ""
            if (win.mode === "sets") {
                var cnt = item.count || 0
                var unit = cnt === 1 ? "wallpaper" : "wallpapers"
                return win.titleCase(item.name) + "  (" + cnt + " " + unit + ")"
            }
            return win.titleCase(item.title || item.name || "")
        }
        color: win.foreground
        style: Text.Outline
        styleColor: Qt.rgba(win.dimColor.r, win.dimColor.g, win.dimColor.b, 0.85)
        font.pixelSize: 26
        font.weight: Font.DemiBold
        horizontalAlignment: Text.AlignHCenter
        elide: Text.ElideRight
    }

    // Live type-to-filter text (appears when typing, exact Omarchy style)
    Text {
        id: filterLabel
        visible: win.filterText.length > 0
        anchors.top: selectedLabel.bottom
        anchors.topMargin: 6
        anchors.horizontalCenter: parent.horizontalCenter
        width: win.expandedWidth
        text: "Filter: " + win.filterText
        color: win.selectedBorder
        style: Text.Outline
        styleColor: Qt.rgba(win.dimColor.r, win.dimColor.g, win.dimColor.b, 0.85)
        font.pixelSize: 16
        font.weight: Font.Medium
        horizontalAlignment: Text.AlignHCenter
        elide: Text.ElideRight
    }

    // Subtle single-line keybinding footer hint
    Rectangle {
        visible: win.filterText.length === 0
        anchors.top: selectedLabel.bottom
        anchors.topMargin: 10
        anchors.horizontalCenter: parent.horizontalCenter
        radius: 999
        color: Qt.rgba(win.dimColor.r, win.dimColor.g, win.dimColor.b, 0.72)
        height: 26
        width: hintText.implicitWidth + 24

        Text {
            id: hintText
            anchors.centerIn: parent
            text: win.mode === "sets"
                  ? "← → Cycle Sets  ·  Enter Select Set  ·  ↓ Browse Set  ·  Alt+A ASCII  ·  Alt+T FX  ·  Ctrl+O Folder  ·  Esc Close"
                  : "← → Cycle Wallpapers  ·  Enter Apply  ·  Space Preview  ·  ↑ Sets  ·  Alt+A ASCII  ·  Alt+T FX  ·  Esc Close"
            color: win.mutedFg
            font.pixelSize: 12
            font.weight: Font.Medium
        }
    }
}
