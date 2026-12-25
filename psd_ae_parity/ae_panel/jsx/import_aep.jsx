/* PSD panel - import a finished .aep into the project that is ALREADY open in
 * this After Effects (GUI). ES3 only, ASCII only (loaded through evalScript).
 *
 * Contract: psdImportAep(aepPath, wantedFolderName) returns one line
 *   OK|<folder name>|<items inside>        master at root, assets in folder
 *   OK_UNNAMED|<name>                      import succeeded, layout incomplete
 *   ERR_NO_PROJECT|                        no project object in this AE
 *   ERR_NO_FILE|<path>                     the .aep is not on disk
 *   ERR_IMPORT|<message>                   AE refused the import
 *
 * psdDepthSnapshot reads project depth only for a 16-bit source.
 * psdDepthImport rechecks the snapshot, optionally switches 8 to 16,
 * restores depth on failure and wraps the unchanged tracked reply.
 * The legacy entry point imports and organizes only the new items. It never opens, creates,
 * saves or closes a project, and never touches the render queue.
 */
function psdImportAep(aepPath, wantedName) {
  var i, item, f, proj, io, imported, name, folderName, undoOpen = false;

  var previous = {}, importedOK = false;

  function arrange(folder) {
    var k, it, loose = [], named = [], masks = [], bin, master;
    // Snapshot before moving: parentFolder assignment reindexes the collection.
    for (k = 1; k <= folder.numItems; k++) {
      it = folder.item(k);
      if (it instanceof CompItem) {
        loose.push(it);
        if (it.name === folderName) { named.push(it); }
      } else if (it instanceof FootageItem && it.file &&
                 /^matte_-?[0-9]+\.png$/i.test(it.file.name)) {
        masks.push(it);
      }
    }
    // Old exports can have multiple direct comps and unfiled matte PNGs.
    // Never guess between ambiguous names or touch another imported project.
    master = loose.length === 1 ? loose[0] : (named.length === 1 ? named[0] : null);
    if (master) { master.parentFolder = proj.rootFolder; }
    if (masks.length) {
      bin = folder.items.addFolder("\u906e\u7f69 PNG");
      for (k = 0; k < masks.length; k++) { masks[k].parentFolder = bin; }
    }
    return !!master;
  }

  function topLevelNameTaken(candidate) {
    var k, it;
    for (k = 1; k <= proj.numItems; k++) {
      it = proj.item(k);
      if (it.parentFolder === proj.rootFolder && it.name === candidate) {
        return true;
      }
    }
    return false;
  }

  try {
    if (typeof app === "undefined" || !app.project) { return "ERR_NO_PROJECT|"; }
    proj = app.project;
    f = new File(aepPath);
    if (!f.exists) { return "ERR_NO_FILE|" + aepPath; }

    folderName = String(wantedName || "");
    if (folderName === "") { folderName = decodeURI(f.name); }
    name = folderName;
    i = 2;
    while (topLevelNameTaken(name)) {
      name = folderName + " (" + i + ")";
      i += 1;
    }

    for (i = 1; i <= proj.rootFolder.numItems; i++) {
      item = proj.rootFolder.item(i);
      if (item instanceof FolderItem) { previous[item.id] = true; }
    }
    app.beginUndoGroup("\u5bfc\u5165 PSD \u91cd\u5efa\u5de5\u7a0b");
    undoOpen = true;
    io = new ImportOptions(f);
    imported = proj.importFile(io);

    importedOK = true;
    // Some hosts omit the return folder. Accept only one newly created bin.
    if (!(imported instanceof FolderItem) || previous[imported.id]) {
      imported = null;
      for (i = 1; i <= proj.rootFolder.numItems; i++) {
        item = proj.rootFolder.item(i);
        if (item instanceof FolderItem && !previous[item.id]) {
          if (imported) { return "OK_UNNAMED|"; }
          imported = item;
        }
      }
    }
    if (!imported) { return "OK_UNNAMED|"; }
    var organized = arrange(imported);
    imported.name = name;
    if (!organized) { return "OK_UNNAMED|" + imported.name; }
    return "OK|" + imported.name + "|" + imported.numItems;
  } catch (e) {
    // A layout error must not invite a second import of the same project.
    if (importedOK) { return "OK_UNNAMED|" + (imported ? imported.name : ""); }
    return "ERR_IMPORT|" + String(e);
  } finally {
    if (undoOpen) {
      try { app.endUndoGroup(); } catch (e2) {}
    }
  }
}

/* Snapshot before import so the panel can distinguish an untitled project
 * from an existing file. Unknown is distinct from an empty path. */
function psdImportTracked(aepPath, wantedName) {
  var prefix = "?", current;
  try {
    current = app.project.file;
    prefix = encodeURIComponent(current ? current.fsName : "");
  } catch (readErr) {}
  return prefix + "|" + psdImportAep(aepPath, wantedName);
}

function psdDepthSnapshot() {
  try {
    var p = app.project, depth = p.bitsPerChannel, blank = false, token = "?";
    try {
      var file = p.file;
      token = (file ? encodeURIComponent(file.fsName) : "") + ":" + p.revision;
      blank = file === null && p.numItems === 0 && p.rootFolder.numItems === 0;
    } catch (unknown) {}
    return "DEPTH|" + depth + "|" + (blank ? "empty" : "busy") + "|" + token;
  } catch (e) { return "ERR_NO_PROJECT|"; }
}

function psdDepthImport(path, name, snapshot, change) {
  if (snapshot !== psdDepthSnapshot()) { return "changed|?|ERR_IMPORT|PROJECT_CHANGED"; }
  var p = app.project, switched = false, result, original = p.bitsPerChannel;
  try {
    if (change && original === 8) {
      switched = true;
      p.bitsPerChannel = 16;
      if (p.bitsPerChannel !== 16) { throw new Error("BPC_SET_FAILED"); }
    }
    result = psdImportTracked(path, name);
    if (/^[^|]*\|OK(_UNNAMED)?\|/.test(result)) {
      return (switched ? "switched" : String(original)) + "|" + result;
    }
  } catch (e) { result = "?|ERR_IMPORT|" + String(e); }
  if (switched) {
    try {
      p.bitsPerChannel = original;
      if (p.bitsPerChannel !== original) { throw new Error("BPC_RESET_FAILED"); }
    } catch (rollback) { return "rollback_failed|" + result; }
  }
  return "failed|" + result;
}
