import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { mkdir, rmdir, writeFile, unlink, readFile, access } from 'node:fs/promises';
const exec = promisify(execFile);
const nativeFlash = 'qwen38-flash-next-v31-candidate';
const nativeQwen = 'qwen38-27b-v31-candidate';
const chat = 'example-chat-q4';
const flash = new Set(['qwen38-flash-next-fast','qwen38-flash-next-96k','qwen38-flash-next-expert-cache-64k',nativeFlash,nativeQwen,chat]);
const port = (id: string) => id === nativeQwen ? 9251 : (id === nativeFlash ? 9250 : (id === chat ? 9240 : 9237));
const unit = (id: string) => `miniv-flash-next@${id}.service`;
const pause = (ms: number) => new Promise(r=>setTimeout(r,ms));

export default function(pi: any) {
  if (homedir() !== '__HOME__') throw new Error('MiniV selector: wrong host HOME');
  let owned: string | null = null;
  const lease = process.env.MINIV_SELECTOR_LEASE_PATH || '/run/user/1000/pi-dev-selector-lease';
  const maintenance = process.env.MINIV_MAINTENANCE_LOCK_PATH || join(homedir(), '.cache/miniv-router-maintenance.lock');
  let leased = false;
  let touchedRouter = false;
  let error: string | null = null;
  let chain: Promise<any> = Promise.resolve();
  async function ctl(action:string, name:string) {
    return exec('systemctl',['--user',action,name],{timeout:900000,maxBuffer:16384});
  }
  async function active(id:string) {
    const r = await ctl('show',unit(id));
    return /^ActiveState=(active|activating|deactivating)$/m.test(r.stdout);
  }
  async function json(url:string) {
    const r = await fetch(url,{signal:AbortSignal.timeout(4000)});
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return r.json() as Promise<any>;
  }
  async function waitReady(id:string) {
    const deadline=Date.now()+900000;
    while (Date.now()<deadline) {
      if (!(await active(id))) throw new Error(`${id}: service stopped while loading`);
      try {
        await json(`http://127.0.0.1:${port(id)}/health`);
        const m=await json(`http://127.0.0.1:${port(id)}/v1/models`);
        if(m.data?.some((x:any)=>x.id===id)) return;
      } catch {}
      await pause(2000);
    }
    throw new Error(`${id}: readiness timeout`);
  }
  async function ensureRouter(id:string) {
    const base='http://127.0.0.1:9161';
    const deadline=Date.now()+300000;
    while(true) {
      const models=await json(base+'/v1/models');
      const loaded=models.data.filter((m:any)=>m.status?.value==='loaded');
      if(loaded.length===1 && loaded[0].id===id) return;
      const slots=loaded.length===1 ? await json(base+'/slots?model='+encodeURIComponent(loaded[0].id)) : [];
      if(loaded.length===0 || (slots.length && slots.every((s:any)=>s.is_processing===false))) break;
      if(Date.now()>=deadline) throw new Error('Router busy; refusing model change');
      await pause(1000);
    }
    // Existing router dispatch loads the alias without generating tokens.
    const res=await fetch(base+'/apply-template',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({model:id,messages:[{role:'user',content:'Readiness check.'}]}),signal:AbortSignal.timeout(900000)});
    if(!res.ok) throw new Error(`Router readiness ${id}: HTTP ${res.status}`);
    const readyDeadline=Date.now()+900000;
    while(true) {
      const models=await json(base+'/v1/models');
      const loaded=models.data.filter((m:any)=>m.status?.value==='loaded');
      if(loaded.length===1 && loaded[0].id===id) return;
      if(Date.now()>=readyDeadline) throw new Error(`Router did not prepare ${id}`);
      await pause(500);
    }
  }
  async function pathExists(path:string) {
    try {await access(path);return true;} catch {return false;}
  }
  async function recoverAbandonedLease() {
    if(leased || !(await pathExists(lease))) return;
    let owner:any;
    try {owner=JSON.parse(await readFile(lease+'/owner.json','utf8'));}
    catch {throw new Error('Selector lease exists but owner metadata is unreadable; refusing custody.');}
    const pid=Number(owner?.pid);
    if(Number.isInteger(pid) && pid>1 && await pathExists(`/proc/${pid}`))
      throw new Error(`Selector lease is owned by live pid ${pid}; refusing custody.`);
    const model=String(owner?.model ?? '');
    if(!flash.has(model)) throw new Error('Abandoned selector lease has an invalid model; refusing automatic cleanup.');
    if(await active(model)) {
      await ctl('stop',unit(model));
      const deadline=Date.now()+600000;
      while(await active(model)) {
        if(Date.now()>=deadline) throw new Error(`${model}: abandoned lease cleanup timeout`);
        await pause(1000);
      }
    }
    await unlink(lease+'/owner.json');
    await rmdir(lease);
    await json('http://127.0.0.1:9161/health');
  }
  async function release() {
    if (!owned) return;
    const prev=owned;
    await ctl('stop',unit(prev));
    if(await active(prev)) throw new Error(`${prev}: stop incomplete`);
    owned=null;
    if(leased) {await unlink(lease+'/owner.json');await rmdir(lease);leased=false;}
    await json('http://127.0.0.1:9161/health');
  }
  async function ensure(model:any,ctx:any) {
    const desired=((model?.provider==='miniv-flash-next' && flash.has(model.id)) || (model?.provider==='miniv-flash-next-v31' && model.id===nativeFlash) || (model?.provider==='miniv-qwen-v31' && model.id===nativeQwen) || (model?.provider==='miniv-example-chat-q4' && model.id===chat))?model.id:null;
    // The maintenance marker is expected while THIS session owns Flash.
    // Keep same-lane requests live; release before any lane/model change.
    if (leased && owned) {
      if (desired===owned) {await waitReady(desired);return;}
      await release();
    }
    if(await pathExists(maintenance)) {
      await exec('__MINIV_STACK_HOME__/lanes/bin/miniv-flash-custody',
        ['recover-orphan'],{timeout:65000,maxBuffer:16384});
      if(await pathExists(maintenance)) throw new Error(`MiniV maintenance active: ${maintenance}`);
    }
    await recoverAbandonedLease();
    if (desired===owned && desired) {await waitReady(desired);return;}
    if(owned) await release();
    // Never take ownership of an independent session/campaign's Flash unit.
    for(const id of flash) if(await active(id)) throw new Error('Flash is owned by another session; finish that session first.');
    if(desired) {
      await mkdir(lease,{mode:0o700});
      leased=true;
      await writeFile(lease+'/owner.json',JSON.stringify({pid:process.pid,model:desired}),{mode:0o600});
      ctx.ui.notify(`Cargando ${desired}; espera sin cerrar la sesión…`,'info');
      owned=desired; // Cleanup responsibility includes a failed startup.
      try {
        // The bridge recovery is qualified for the protected default. Stage
        // that target before custody, not an on-demand alias through its bridge.
        if(desired===nativeFlash || desired===nativeQwen) await ensureRouter('architect-35b-q6');
        await ctl('start',unit(desired));await waitReady(desired);
      }
      catch(e) {try{await release();}catch{}throw e;}
      ctx.ui.notify(`${desired} listo`,'info');
    } else {
      if(model?.provider==='miniv-production' && (model.id===nativeQwen || model.id==='architect-35b-q6')) {
        if(model.id===nativeQwen) touchedRouter=true;
        await ensureRouter(model.id);
        if(model.id==='architect-35b-q6') touchedRouter=false;
      } else await json('http://127.0.0.1:9161/health');
    }
  }
  async function transition(model:any,ctx:any) {
    const job=chain.then(async()=>{
      try {await ensure(model,ctx);error=null;ctx.ui.setStatus('miniv-selector',`MiniV: ${model?.id ?? 'sin modelo'}`);}
      catch(e) {error=String(e);ctx.ui.notify(`Cambio bloqueado: ${error}`,'error');}
    });
    chain=job.catch(()=>{});await job;
  }
  pi.on('session_start',async(_e:any,ctx:any)=>{await transition(ctx.model,ctx);});
  pi.on('model_select',(e:any,ctx:any)=>{void transition(e.model,ctx);});
  pi.on('input',async(_e:any,ctx:any)=>{
    await transition(ctx.model,ctx);
    // Print mode (--print / piped stdin) has no TUI to show ctx.ui.notify(): a blocked
    // input used to end the run silently with rc=0 (false pass for E2E scripts).
    if(error) {
      if(!process.stdout.isTTY) console.error('[miniv-selector] input bloqueado: '+error);
      return {action:'handled'};
    }
    return {action:'continue'};
  });
  pi.on('before_provider_request',async(e:any,ctx:any)=>{
    await chain;
    if(error) {
      ctx.ui.notify(`Inferencia bloqueada localmente: ${error}`,'error');
      // Abort the active Pi operation before transport. Never send a deliberately
      // malformed request to the server: that loses cancellation/custody semantics.
      ctx.abort();
      return e.payload;
    }
    if(ctx.model?.provider==='miniv-flash-next-v31' && ctx.model.id===nativeFlash) {
      return {...e.payload,cache_prompt:true,chat_template_kwargs:{...(e.payload?.chat_template_kwargs ?? {}),enable_thinking:false}};
    }
    return e.payload;
  });
  pi.on('session_shutdown',async(_e:any,ctx:any)=>{
    await chain;
    try{await release();if(touchedRouter){await ensureRouter('architect-35b-q6');touchedRouter=false;}}catch(e){ctx.ui.notify(`Restore pendiente: ${String(e)}`,'error');}
  });
}
