/* First frame of the V3 root in an isolated After Effects instance. */
(function () {
    var bootstrap = new File("@@BOOTSTRAP@@");
    if (!bootstrap.open("r")) { return; }
    var config = new File(bootstrap.readln().substring(12)); // CONFIG_PATH=
    bootstrap.close();
    if (!config.open("r")) { return; }
    var lines = config.read().split(/\r?\n/), args = {}, i, at;
    config.close();
    for (i = 0; i < lines.length; i++) {
        at = lines[i].indexOf("|");
        if (at > 0) { args[lines[i].substring(0, at)] = decodeURIComponent(lines[i].substring(at + 1)); }
    }
    var log = new File(args.LOG);
    function report(message) {
        log.encoding = "UTF-8";
        if (!log.open("a")) { throw new Error("cannot write render status"); }
        log.writeln(String(message).replace(/[\r\n]/g, " "));
        log.close();
    }

    if (!args.RUN_ID || $.getenv("PSP_COMPARE_HOST") !== args.RUN_ID ||
        !app.project || app.project.file || app.project.numItems !== 0) {
        report("ISOLATION_ABORT: After Effects did not start in the dedicated empty instance");
        return;
    }

    try {
        app.beginSuppressDialogs();
        var input = new File(args.AEP_IN), output = new File(args.OUTBASE + "_[#####].tif");
        if (!input.exists || !output.parent.exists) { throw new Error("project or output folder missing"); }
        app.open(input);
        var project = app.project, root = null, item, rootFolderId = project.rootFolder.id;
        for (i = 1; i <= project.numItems; i++) {
            item = project.item(i);
            if (!(item instanceof CompItem) || item.name !== args.COMP || item.parentFolder.id !== rootFolderId) { continue; }
            if (root) { throw new Error("ambiguous V3 root composition: " + args.COMP); }
            root = item;
        }
        if (!root) { throw new Error("V3 root composition missing: " + args.COMP); }
        $.evalFile(new File(args.RENDER_SCRIPT));
        psdRenderCompareFrame(project, root, output, report);
    } catch (e) {
        report("ERROR: " + e + " (line " + e.line + ")");
    } finally {
        try { app.project.close(CloseOptions.DO_NOT_SAVE_CHANGES); }
        finally { app.quit(); }
    }
}());
