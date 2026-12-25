const assert = require('node:assert/strict'), vm = require('node:vm'), fs = require('node:fs');
const panel = __dirname + '/../ae_panel/';
const js = fs.readFileSync(panel + 'js/main.js', 'utf8');
const jsx = fs.readFileSync(panel + 'jsx/import_aep.jsx', 'utf8');
const controller = js.slice(js.indexOf('function stripExt('), js.indexOf('/* ---- 同步子合成'));
function trial(initial, count, action, legacy, fail, saved) {
  let depth = initial, reads = 0, calls = 0, marker, items = count;
  const project = {
    file: saved ? {fsName: 'C:/当前.aep'} : null, revision: 1,
    get bitsPerChannel() { reads++; return depth; }, set bitsPerChannel(n) { depth = n; },
    get numItems() { return items; }, item(){return {};}, rootFolder: {numItems: count,item(){return {};}},
    importFile() { calls++; if (fail) throw Error('failed'); }
  };
  const ae = { app: {project, beginUndoGroup(){}, endUndoGroup(){}},
    File: function(){this.exists=true;}, ImportOptions: function(){}, FolderItem: function(){} };
  const el = {}, $ = id => el[id] || (el[id] = {hidden:true});
  const ctx = { $, lastAep:'out.aep', psdPath:'first.psd', cfg:{statePath:'state.txt'},
    running:false, importing:false, imported:false, depth16: !legacy,
    say(){}, cutDir(){return '';}, refreshConversionControls(){},
    window:{location:{pathname:'/'}, __adobe_cep__:{evalScript(code,done){
      done(vm.runInNewContext(code,ae));
    }}},
    fs:{readFileSync(){return jsx;},writeFileSync(p,v){marker=JSON.parse(v);},unlinkSync(){marker=null;}}
  };
  vm.runInNewContext(controller + '\nimportIntoCurrentProject();',ctx);
  if (action) {
    assert.equal($('depthChoice').hidden,false);
    assert.equal(calls,0); assert.equal(marker,undefined);
    if (action==='changed') { project.revision++; action='Switch'; fail='changed'; }
    $('depth'+action).onclick();
  }
  assert.equal(ctx.importing,false);
  assert.equal($('depthChoice').hidden,true);
  if (action==='Cancel'||fail==='changed') {
    assert.equal(calls,0); assert.equal(depth,initial); return;
  }
  assert.equal(calls,1);
  if (legacy) assert.equal(reads,0);
  if (fail) { assert.equal(depth,initial); assert.equal(ctx.imported,false); return; }
  assert.equal(marker.file,saved?'C:/当前.aep':'');
  assert.equal(marker.status,'imported');
  assert.equal(ctx.imported,true);
  if (!legacy && initial===8 && action!=='Keep') {
    assert.equal(depth,16);
    assert.match($('next').textContent,/当前工程已切换到 16 位深度（16 bpc）/);
  } else assert.equal(depth,initial);
  if (initial===32 && !legacy) assert.match($('next').textContent,/更高精度/);
}
for (const depth of [8,16,32]) { trial(depth,0); trial(depth,1,null,true); }
for (const act of ['Keep','Cancel','Switch','changed']) trial(8,1,act);
trial(8,0,'Keep',false,false,true);
trial(8,0,null,false,true);


