"""Exercise the production JSX with AE-like identity, ordering and matte rules."""
from pathlib import Path
import shutil
import subprocess
import unittest


JSX = Path(__file__).resolve().parents[1] / "jsx" / "psd2ae_build.jsx"
MODEL = r"""
const assert = require('node:assert/strict');
function w(message) {}
class TextLayer {}
class ShapeLayer {}
function value(v){ return {value:v, setValue(x){this.value=x}}; }
function File(path){this.fsName=path;}
const app={fonts:{getFontsByPostScriptName(){return [{isSubstitute:false}]}}};
{
    const orig={pointText:true,tracking:0,allCaps:false,fontSize:12,text:"TEST",font:"Declared"};
    const s=value([-100,100]), p=value([120,200]), letters=[{},{},{},{}];
    const tp=value({...orig,fontLocation:"wrong.ttf",characterRange(i){return letters[i]}});
    const props={"ADBE Scale":s,"ADBE Position":p,"ADBE Rotate Z":value(0),
                 "ADBE Anchor Point":value([0,0]),"ADBE Text Document":tp};
    const t={property(){return {property(n){return props[n]}}},
             sourceRectAtTime(){return {width:50}}};
    const row=["Y",1,"Other","aligned",12,50,10,11,200,250,"0","0,2,-3,0","face.ttf"];
    Object.defineProperty(tp.value,"fontObject",{set(f){this.font="Other"},get(){return {isSubstitute:false}}});
    assert.equal(v3ApplyLayout(t,orig,row),false);
    assert.equal(tp.value,orig);
    assert.deepEqual(s.value,[-100,100]);
    assert.deepEqual(p.value,[120,200]);
    tp.value={...orig,fontLocation:"face.ttf",fontObject:{isSubstitute:false},characterRange(i){return letters[i]}};
    row[2]="Declared";row[3]="spacing";
    assert.equal(v3ApplyLayout(t,orig,row),true);
    assert.equal(letters[2].tracking,-3);
    assert.ok(s.value[0]<0);
    assert.deepEqual(p.value,[200,250]);
}
{
    // Black at full strength makes Color Dodge invisible. Mix effect RGB
    // using Compositing Options and leave All Masks and source alpha alone.
    const mix=value(100), color=value(null);
    const fx={property(k){
        if(k==="ADBE Fill-0002") return color;
        assert.equal(k,"ADBE Effect Built In Params");
        return {property(p){assert.equal(p,"ADBE Effect Mask Opacity");return mix}};
    }};
    v3DodgeFill({property(){return {addProperty(k){assert.equal(k,"ADBE Fill");return fx}}}},130/255);
    assert.deepEqual(color.value,[0,0,0,1]);
    assert.ok(Math.abs(mix.value-49.0196078)<1e-6);
    assert.ok(Math.abs(1-v3FillMix(fx).value/100-130/255)<1e-6);
}
for (const mirrored of [true,false]) {
    const scale=value([mirrored?-100:100,100]),pos=value([0,0]);
    const props={"ADBE Position":pos,"ADBE Scale":scale,"ADBE Rotate Z":value(0),
                 "ADBE Anchor Point":value([0,0])};
    const t={property(){return {property(n){return props[n]}}},
             sourceRectAtTime(){return {left:5,top:-20,width:100,height:20}}};
    v3FitTextBox(t,["Q",12,100,50,180,66]);
    assert.deepEqual(scale.value,[mirrored?-80:80,80]);
    assert.deepEqual(pos.value,[mirrored?184:96,66]);
    scale.setValue([100,100]);pos.setValue([0,0]);
    v3FitTextBox(t,["Q",12,100,50,190,66,"point"]);
    assert.deepEqual(scale.value,[100,100]);
    v3FitTextBox(t,["Q",12,100,50,180,66,"point"]);
    assert.deepEqual(scale.value,[80,80]);
}
function fixture() {
    const layers=[], c={get numLayers(){return layers.length},layer(i){return layers[i-1]}};
    const first={id:10,name:"original group",enabled:true}, inner=new TextLayer();
    const body={usedIn:[c],numLayers:1,layer(){return inner},remove(){this.removed=true}};
    const props={"ADBE Position":value([450,300]),"ADBE Anchor Point":value([450,300]),
                 "ADBE Scale":value([100,100]),"ADBE Rotate Z":value(0),"ADBE Opacity":value(40)};
    const settings={"ADBE Transform Group":{property(k){return props[k]}},
                    "ADBE Mask Parade":{numProperties:0},"ADBE Effect Parade":{numProperties:0},
                    "ADBE Layer Styles":{numProperties:0,enabled:false}};
    const holder={id:20,name:"label",enabled:true,source:body,containingComp:c,startTime:0,stretch:100,
                  property(k){return settings[k]},remove(){layers.splice(layers.indexOf(this),1);body.usedIn=[]}};
    layers.push(first,holder);
    inner.copyToComp=function(){
        const opacity=value(50), t=new TextLayer();
        Object.assign(t,{id:30,scale:[-76,76],opacity,
            property(k){return k==="ADBE Transform Group"?{property(){return opacity}}:settings[k]},
            moveBefore(old){this.remove();layers.splice(layers.indexOf(old),0,this)},
            setTrackMatte(m,kind){this.trackMatteLayer=m;this.trackMatteType=kind},
            remove(){layers.splice(layers.indexOf(this),1)}});
        layers.splice(1,0,t); // selected item is not the first layer
    };
    return {holder,body,inner,layers,first,props,settings};
}
{
    const f=fixture(), mask={id:88};
    Object.assign(f.holder,{hasTrackMatte:true,trackMatteLayer:mask,trackMatteType:7});
    assert.equal(v3PlaceNative(f),"");
    assert.deepEqual(f.layers.map(l=>l.id),[10,30]);
    assert.equal(f.first.name,"original group");
    const placed=f.layers[1];
    assert.equal(placed.name,"label");
    assert.equal(placed.opacity.value,20);
    assert.deepEqual(placed.scale,[-76,76]);
    assert.equal(placed.trackMatteLayer,mask);
    assert.equal(placed.trackMatteType,7);
    assert.ok(f.body.removed);
}
for (const guard of [
    f=>{f.styles=[["S","3","patternFill","1","1","main","1"]]},
    f=>{f.first.source=f.body}, f=>{f.first.parent=f.holder},
    f=>{f.body.usedIn.push({})}, f=>{f.props["ADBE Rotate Z"].value=12},
    f=>{f.settings["ADBE Mask Parade"].numProperties=1},
    f=>{f.inner.copyToComp=function(){}},
    f=>{f.inner.copyToComp=function(){throw new Error("copy failed")}},
    f=>{f.settings["ADBE Layer Styles"]={numProperties:1,property(){return {
        matchName:"patternFill/enabled",canSetEnabled:true}}}}
]) {
    const f=fixture(); guard(f);
    assert.ok(v3PlaceNative(f));
    assert.deepEqual(f.layers.map(l=>l.id),[10,20]);
    assert.equal(f.first.name,"original group");
    assert.ok(!f.body.removed);
}
"""


@unittest.skipUnless(shutil.which("node"), "node missing")
class DirectLayerTests(unittest.TestCase):
    def test_native_placement_and_safe_fallback(self):
        source = JSX.read_text(encoding="ascii")
        program = (source[source.index("var STYLE_MENU"):source.index("var STYLE_IDS")]
                   + source[source.index("function v3FillMix"):source.index("function v3GroupFill")]
                   + source[source.index("function v3FitTextBox"):source.index("function v3Host(")]
                   + source[source.index("function v3CopyLayer"):source.index("function v3Text")]
                   + source[source.index("function v3CopyStyleValues"):source.index("function v3GroupAdjustment")])
        result = subprocess.run(["node", "-"], input=program + MODEL, text=True,
                                capture_output=True, encoding="utf8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_mask_addresses_and_readback_ignore_unrelated_mattes(self):
        source = JSX.read_text(encoding="ascii")
        program = (source[source.index("function v3Resolve"):source.index("function v3HostStyles")]
                   + source[source.index("function v3Audit"):source.index("function v3Import")])
        fixture = r"""
const assert = require('node:assert/strict');
const TrackMatteType = {ALPHA: 1};
const lines = [];
function w(s){ lines.push(s); }
class FootageItem { constructor(name){ this.file = {name,fsName:name}; } }
class ShapeLayer {}
class CompItem {
    constructor(...layers){this.layers=layers;this.numLayers=layers.length;}
    layer(i){return this.layers[i-1];}
}
function host(id, source){
    return {id,name:"group",source,property(){return {numProperties:0}}};
}
const psd = {fsName:"a.psd"};
const first=host(4,new FootageItem("a.psd")), second=host(6,new FootageItem("a.psd"));
const root=new CompItem(first,second);
const addr=["1,2,group"];
const row=["L",27,"pixel","mask","source",1,2,3,4,...addr];
assert.equal(v3Resolve(root,row,psd),second);
assert.equal(v3Resolve(root,row,{fsName:"other.psd"}),null);
assert.equal(v3Resolve(new CompItem(first),row,psd),null);
const m=host(18,new FootageItem("matte_27.png"));
Object.assign(first,{hasTrackMatte:true,trackMatteType:1,trackMatteLayer:m});
const check=["K",27,...addr];
v3Audit(root,check);
assert.equal(lines.pop(),"V3 AUDIT 27 6 0 0 0 0");
Object.assign(second,{hasTrackMatte:true,trackMatteType:1,trackMatteLayer:m});
v3Audit(root,check);
assert.equal(lines.pop(),"V3 AUDIT 27 6 0 0 18 1");
second.trackMatteType=2;
v3Audit(root,check);
assert.equal(lines.pop(),"V3 AUDIT 27 6 0 0 0 0");
"""
        result = subprocess.run(["node", "-"], input=program + fixture, text=True,
                                capture_output=True, encoding="utf8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
