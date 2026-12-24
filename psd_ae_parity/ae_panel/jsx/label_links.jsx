// ES3. Shared by the conversion host and the current-comp panel action.
// The only AE write in the classifier is Layer.label. All indices are local.
function psdLabelLinks(comp, clipGroup, log) {
    var n=comp.numLayers, layers=[], parent=[], original=[], buckets={}, groups=[];
    var result={groups:0, layers:0, changed:0, skipped:0, reused:0};
    var palette=[11,9,14,7,1,5,10,15,4,6,3,12,8,2,13,16], reserved={}, colors=[];
    var i, j, l, fx, item, ref, key, group, src, base=0, ambiguous=false;
    function root(k) {
        while (parent[k]!==k) {
            parent[k]=parent[parent[k]];
            k=parent[k];
        }
        return k;
    }
    function link(a,b) {
        if (b>=1 && b<=n && b===Math.floor(b) && a!==b) { parent[root(b)]=root(a); }
    }
    function connect(k, other) {
        if (other && layers[other.index]===other) { link(k,other.index); }
    }
    for (i=1;i<=n;i++) {
        layers[i]=comp.layer(i);
        original[i]=layers[i].label;
        parent[i]=i;
    }
    for (i=n;i>=1;i--) {
        l=layers[i];
        // A controller null can drive many otherwise independent objects.
        if (l.parent && !l.parent.nullLayer && !l.nullLayer && l.parent.hasVideo && l.hasVideo) {
            connect(i,l.parent);
        }
        if (l.hasTrackMatte) { connect(i,l.trackMatteLayer); }
        fx=l.property("ADBE Effect Parade");
        for (j=1;fx && j<=fx.numProperties;j++) {
            item=fx.property(j);
            if (!/^ADBE Set Matte[23]?$/.test(item.matchName)) { continue; }
            ref=item.property(1);
            if (ref && !ref.numKeys && !ref.expressionEnabled) { link(i,ref.value); }
        }
        // Preserve Underlying Transparency samples everything below. Only
        // identify a base when the stack really has a single color source.
        if (clipGroup) { link(i,n); continue; }
        if (!l.hasVideo || l.nullLayer || l.adjustmentLayer || l.guideLayer) { continue; }
        if (l.preserveTransparency) {
            if (base && !ambiguous) { link(i,base); }
        } else if (l.enabled) {
            if (base) { ambiguous=true; }
            base=i;
        }
    }
    // Stable layer order, independent of the order AE returns references.
    for (i=1;i<=n;i++) {
        key="$"+root(i);
        if (!buckets[key]) {
            buckets[key]={members:[],locked:false};
            groups.push(buckets[key]);
        }
        group=buckets[key];
        group.members.push(i);
        if (layers[i].locked) { group.locked=true; }
    }
    // Avoid mixing a set with unrelated default or custom labels, so AE's
    // Select Label Group remains useful. Never unlock an existing layer.
    for (i=0;i<groups.length;i++) {
        group=groups[i];
        if (!group.locked && group.members.length>1) { continue; }
        if (group.members.length>1) { result.skipped++; }
        for (j=0;j<group.members.length;j++) { reserved[original[group.members[j]]]=true; }
    }
    for (i=0;i<palette.length;i++) {
        if (!reserved[palette[i]]) { colors.push(palette[i]); }
    }
    for (i=0;i<groups.length;i++) {
        group=groups[i];
        if (group.locked || group.members.length<2) { continue; }
        if (!colors.length) { result.skipped++; continue; }
        var color=colors[result.groups%colors.length], changes=0, ids=[];
        try {
            for (j=0;j<group.members.length;j++) {
                var index=group.members[j];
                l=layers[index];
                if (original[index]!==color) {
                    l.label=color;
                    if (l.label!==color) { throw new Error("label readback"); }
                    changes++;
                }
                if (log) { ids.push(l.id); }
            }
        } catch (e) {
            for (j=0;j<group.members.length;j++) {
                var k=group.members[j];
                try { if (layers[k].label!==original[k]) { layers[k].label=original[k]; } } catch (restore) {}
            }
            result.skipped++;
            continue;
        }
        if (result.groups>=colors.length) { result.reused++; }
        result.groups++;
        result.changed+=changes;
        result.layers+=group.members.length;
        if (log) { log("LABEL comp="+comp.id+" slot="+color+" layers="+ids.join(",")); }
    }
    return result;
}

function psdLabelTree(master, log, clipComps) {
    var pending=[master], seen={}, comps=0, groups=0, layers=0, skipped=0, reused=0;
    while (pending.length) {
        var c=pending.pop();
        if (!(c instanceof CompItem) || seen[c.id]) { continue; }
        seen[c.id]=true;
        try {
            for (var i=1;i<=c.numLayers;i++) {
                var src=c.layer(i).source;
                if (src instanceof CompItem) { pending.push(src); }
            }
            var r=psdLabelLinks(c,clipComps && clipComps[c.id],log);
            if (r.groups) { comps++; }
            groups+=r.groups;
            layers+=r.layers;
            skipped+=r.skipped;
            reused+=r.reused;
        } catch (err) { log("LABEL skip comp="+c.id+" "+String(err)); }
    }
    log("LABELS comps="+comps+" groups="+groups+" layers="+layers+" skipped="+skipped+" reused="+reused);
}

function psdLabelActiveComp() {
    var undo=false;
    try {
        var viewer=app.activeViewer;
        if (!viewer || viewer.type!==ViewerType.VIEWER_COMPOSITION || !viewer.setActive()) { return "NO_COMP"; }
        var c=app.project.activeItem;
        if (!(c instanceof CompItem)) { return "NO_COMP"; }
        app.beginUndoGroup("\u5173\u8054\u56fe\u5c42\u540c\u8272");
        undo=true;
        var r=psdLabelLinks(c,false,null);
        return ["OK",r.groups,r.layers,r.changed,r.skipped,r.reused].join("|");
    } catch (e) { return "ERROR"; }
    finally { if (undo) { app.endUndoGroup(); } }
}
