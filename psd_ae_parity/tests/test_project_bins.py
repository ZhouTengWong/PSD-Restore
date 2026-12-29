"""Exercise the generated project and GUI import against a live, reindexing tree."""
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
MODEL = r"""
const assert = require('node:assert/strict');
let serial = 0, calls = 0, before = "", depth = 0;
class Item {
    constructor(name, folder) { this.id = ++serial; this.name = name; this.parentFolder = folder; }
    get parentFolder() { return this.parent; }
    set parentFolder(f) {
        if (this.parent) this.parent.children.splice(this.parent.children.indexOf(this), 1);
        if (f) f.children.push(this);
        this.parent = f;
    }
}
class FolderItem extends Item {
    constructor(name, parent) {
        super(name, parent);
        this.children = [];
        this.items = {addFolder: name => new FolderItem(name, this)};
    }
    get numItems() { return this.children.length; }
    item(i) { return this.children[i - 1]; }
}
class CompItem extends Item {}
class FootageItem extends Item {
    constructor(name, folder) { super(name, folder); this.file = {name}; }
}
function File(path) { this.name = path; this.exists = true; }
function ImportOptions(file) { this.file = file; }
function project() {
    const top = new FolderItem("root");
    return { rootFolder:top, items:top.items, get numItems(){return top.numItems;},
        item(i){return top.item(i);}, importFile(io){return new FootageItem(io.file.name, top);},
        get file(){ if (before===null) throw Error("bad path"); return before ? {fsName:before} : null; } };
}
const app = {project:project(),beginUndoGroup(){depth++},endUndoGroup(){depth--}};
const top = app.project.rootFolder, sub = new CompItem("same",top), root = new CompItem("same",top);
const nested = new FolderItem("already filed",top), keep = new CompItem("same",nested);
const ordinary = new FootageItem("logo.png",top);
const masks = [1,2,3].map(i=>importMatteFootage(new ImportOptions(new File("matte_"+i+".png"))));
organizeGeneratedComps(root);
assert.deepEqual(top.children.filter(x=>x instanceof CompItem),[root]);
assert.equal(sub.parentFolder.name,"子合成");
assert.equal(keep.parentFolder,nested);
assert.equal(ordinary.parentFolder,top);
assert.deepEqual(masks[0].parentFolder.children,masks);
assert.equal(masks[0].parentFolder.name,"遮罩 PNG");
app.project=project();
organizeGeneratedComps(new CompItem("solo",app.project.rootFolder));
assert.equal(app.project.numItems,1);
function imported(mode, current) {
    app.project=project();
    const target=app.project.rootFolder, old=new FolderItem("art",target), oldComp=new CompItem("art",old);
    let bundle, main, masks, sibling;
    before=current;
    app.project.importFile=()=>{
        calls++;
        before="changed-after-import";
        if(mode==="failure")throw Error("no import");
        bundle=new FolderItem("generated.aep",target);
        main=new CompItem(mode==="new"?"renamed":"art",bundle);
        if(mode==="new") {
            const assets=new FolderItem("assets",bundle);
            sibling=new CompItem("renamed",assets);
        } else {
            sibling=new CompItem(mode==="ambiguous"?"art":"child",bundle);
            masks=[1,2,3].map(i=>new FootageItem("matte_"+i+".png",bundle));
        }
        return mode==="legacy" ? null : bundle;
    };
    const n=calls, result=psdImportTracked("generated.aep","art");
    assert.equal(calls,n+1);
    assert.equal(depth,0);
    const prefix=(current===null?"?":encodeURIComponent(current))+"|";
    assert.ok(result.startsWith(prefix), result);
    const code=result.slice(prefix.length).split("|")[0];
    assert.equal(oldComp.parentFolder,old);
    if(mode==="failure"){assert.equal(code,"ERR_IMPORT");return;}
    assert.equal(bundle.name,"art (2)");
    assert.equal(bundle.parentFolder,target);
    assert.notEqual(sibling.parentFolder,target);
    if(mode==="ambiguous"){assert.equal(code,"OK_UNNAMED");assert.equal(main.parentFolder,bundle);}
    else {assert.equal(code,"OK");assert.equal(main.parentFolder,target);}
    if(masks) {
        assert.equal(masks[0].parentFolder.parentFolder,bundle);
        assert.deepEqual(masks[0].parentFolder.children,masks);
    }
}
imported("new","D:/我的路径/项目.aep");
imported("legacy","");
imported("ambiguous",null);
imported("failure","D:/saved.aep");
"""


class ProjectBins(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "needs Node")
    def test_standalone_and_imported_layout(self):
        build = (ROOT / "jsx/psd2ae_build.jsx").read_text(encoding="ascii")
        importer = (ROOT / "ae_panel/jsx/import_aep.jsx").read_text(encoding="ascii")
        self.assertIn("organizeGeneratedComps(root);", build)
        self.assertIn('organizeGeneratedComps(comps["1"]);', build)
        self.assertEqual(build.count("importMatteFootage("), 5)  # + Z/E outline footage
        funcs = build[build.index("var MATTE_BIN"):build.index("function v3PixelMatte")]
        run = subprocess.run(["node", "-"], input=funcs + importer + MODEL,
                             capture_output=True, encoding="utf8", timeout=20)
        self.assertEqual(run.returncode, 0, run.stderr)
