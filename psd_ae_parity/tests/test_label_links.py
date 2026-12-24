"""Exercise the ES3 classifier used by the panel and by isolated exports."""
from pathlib import Path
import shutil
import subprocess
import unittest

from psd_ae_parity.ae_headless import AEHeadless
from psd_ae_parity.rebuild.enhance import _label_counts

PKG = Path(__file__).resolve().parents[1]
LABELS = PKG / "ae_panel/jsx/label_links.jsx"

MODEL = r"""
const assert = require("node:assert/strict");
let id=0;
class CompItem {
  constructor(count) {
    this.id=++id;
    this.numLayers=count;
    this.layers=[];
    for(let i=1;i<=count;i++) {
      this.layers[i]={index:i, id:++id, label:11, enabled:true, hasVideo:true,
        name:"same",source:"file",property(){return null}};
    }
  }
  layer(k){return this.layers[k]}
}
const c=new CompItem(10), l=c.layers;
function matte(layer,source){
  layer.hasTrackMatte=true;layer.trackMatteLayer=source;source.enabled=false;
}
function take(layer,index){
  layer.property=()=>({numProperties:1,property(){return {matchName:"ADBE Set Matte3",
    property(){return {value:index}}}}});
}
matte(l[1],l[6]);matte(l[8],l[6]);take(l[1],9);l[3].parent=l[8];
l[4].parent=l[5];
l[10].nullLayer=true;l[7].parent=l[10];l[7].label=9;
const line=psdLabelLinks(c);
assert.equal(line.groups,2);
assert.equal(line.layers,7);
for (const k of [1,3,6,8,9]) assert.equal(l[k].label,l[1].label);
assert.equal(l[4].label,l[5].label);
assert.notEqual(l[1].label,l[4].label);
for(const k of [1,4]) assert(![9,11].includes(l[k].label));
assert.deepEqual([l[2].label,l[7].label,l[10].label],[11,9,11]);
assert.equal(psdLabelLinks(c).changed,0);
const nested=new CompItem(3);
l[1].source=l[2].source=nested;
nested.layer(1).preserveTransparency=true;
assert.equal(psdLabelLinks(nested).groups,0); // two possible bases
nested.layer(2).preserveTransparency=true;
assert.equal(psdLabelLinks(nested).layers,3);
nested.layer(1).preserveTransparency=nested.layer(2).preserveTransparency=false;
assert.equal(psdLabelLinks(nested,true).layers,3); // known PSD clipping group
nested.layer(1).locked=true;
assert.equal(psdLabelLinks(nested,true).skipped,1);
const many=new CompItem(36);
for(let i=1;i<=36;i+=2)matte(many.layer(i),many.layer(i+1));
const r=psdLabelLinks(many);
assert.equal(r.reused,2);
assert.equal(new Set(many.layers.slice(1).map(l=>l.label)).size,16);
assert.equal(psdLabelLinks(many).changed,0);
const stuck=new CompItem(2);
matte(stuck.layer(1),stuck.layer(2));
Object.defineProperty(stuck.layer(2),"label",{get(){return 8},set(v){throw Error("readonly")}});
assert.equal(psdLabelLinks(stuck).skipped,1);
assert.equal(stuck.layer(1).label,11);
const notes=[];
psdLabelTree(c,s=>notes.push(s));
assert.equal(notes.filter(s=>s.startsWith("LABELS ")).length,1);
let begins=0,ends=0;
const ViewerType={VIEWER_COMPOSITION:1};
const app={project:{activeItem:c},beginUndoGroup(){begins++},endUndoGroup(){ends++}};
assert.equal(psdLabelActiveComp(),"NO_COMP");
assert.equal(begins,0);
app.activeViewer={type:1,setActive:()=>true};
nested.layer(1).locked=false;nested.layer(1).preserveTransparency=true;
nested.layer(2).preserveTransparency=true;nested.layer(1).label=16;
l[6].label=16;
assert.equal(psdLabelActiveComp(),"OK|2|7|1|0|0");
assert.equal(nested.layer(1).label,16); // only the current comp
assert.equal(begins,1);assert.equal(ends,1);
"""


class LabelLinksTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "needs Node")
    def test_groups_and_active_comp_undo(self):
        result = subprocess.run(["node", "-"], input=LABELS.read_text("ascii")+MODEL,
                                capture_output=True, text=True, encoding="utf8", timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_counts_require_actual_summary(self):
        lines = ["1.1s | V3 DIRECT 18 shape title | LABELS comps=2"]
        self.assertIsNone(_label_counts(lines))
        lines.append("1.2s | LABELS comps=3 groups=5 layers=12 skipped=0 reused=1")
        self.assertEqual(_label_counts(lines), dict(comps=3, groups=5, layers=12, skipped=0, reused=1))

    def test_export_templates_share_panel_code(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            host = AEHeadless.__new__(AEHeadless)
            host.jsx_dir = str(PKG / "jsx")
            host.temp_root, host.temp_files, host.run_id = tmp, [], "labeltest"
            for file in ("psd2ae_build.jsx", "import_psd.jsx"):
                target = host.stage_jsx(file, "test", "boot.txt")
                source = Path(target).read_text("ascii")
                self.assertIn(LABELS.read_text("ascii"), source)
                self.assertNotIn("// @include-psd-layer-labels", source)
                self.assertIn("boot.txt", source.splitlines()[0])
