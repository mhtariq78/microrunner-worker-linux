import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {readFile} from 'node:fs/promises';
import path from 'node:path';
import {chromium} from 'playwright';

const assets = path.resolve(process.argv[2]);
const executablePath = process.argv[3];
const screenshot = process.argv[4];
const types = {'.html':'text/html','.css':'text/css','.js':'text/javascript','.png':'image/png','.svg':'image/svg+xml'};
const server = createServer(async (req,res)=>{
  const raw = new URL(req.url,'http://localhost').pathname;
  const rel = raw === '/' ? 'index.html' : raw.slice(1);
  const file = path.resolve(assets,rel);
  if (!file.startsWith(assets+path.sep)) {res.writeHead(404).end();return;}
  try {res.writeHead(200,{'Content-Type':types[path.extname(file)]||'application/octet-stream'}).end(await readFile(file));}
  catch {res.writeHead(404).end();}
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
let browser;
try {
  browser = await chromium.launch({headless:true,...(executablePath?{executablePath}:{})});
  const page = await browser.newPage({viewport:{width:900,height:630}});
  const errors=[], external=[];
  page.on('pageerror', err=>errors.push(String(err)));
  page.on('request', req=>{if(!req.url().startsWith('http://127.0.0.1:'))external.push(req.url());});
  await page.goto('http://127.0.0.1:'+server.address().port+'/');
  await page.getByText('Local UI preview', {exact:false}).waitFor();
  await page.getByText('Enrollment not wired in this build',{exact:true}).waitFor();
  const titles = new Map([
    ['Overview','Overview'],['Connection','Connect to Kamaji'],['Agreements','Service hosting agreements'],
    ['Network','Network'],['Jobs & history','Jobs & history'],['Performance','Service performance'],
    ['System','System indicators'],['Diagnostics','Health & diagnostics'],['Runtime','Service runtime'],
    ['Settings','Worker settings'],['About','About']
  ]);
  const nav=page.getByRole('navigation',{name:'Worker sections'});
  for (const [name,title] of titles) {
    await nav.getByRole('button',{name,exact:true}).click();
    await page.getByRole('heading',{name:title,exact:true}).first().waitFor();
    if(name==='Connection') assert.equal(await page.getByText('Send verification code',{exact:true}).count(),0);
    if(name==='Agreements') assert(await page.getByRole('button',{name:'Save agreement'}).isDisabled());
    if(name==='Runtime') {
      await page.getByText('Podman (Linux)',{exact:true}).waitFor();
      const runtime = page.getByRole('region',{name:'Service runtime'});
      await runtime.getByText('Qualification unknown',{exact:true}).waitFor();
      const services = runtime.getByRole('list',{name:'Podman service candidates'});
      assert.equal(await services.getByRole('listitem').count(),15);
      assert.equal(await services.getByText('Unknown',{exact:true}).count(),15);
      for (const name of ['Static Web Hosting','Word to PDF','Screen Share']) {
        assert.equal(await services.getByText(name,{exact:true}).count(),1);
      }
      assert.equal(await runtime.getByRole('combobox').count(),0);
      assert.equal(await runtime.getByText(/Tiny Linux VM|Check Windows prerequisites|Windows Containers/).count(),0);
      if(screenshot) await page.screenshot({path:screenshot});
    }
  }
  assert.deepEqual(errors,[]);
  assert.deepEqual(external,[]);
  console.log('11 V3 sections rendered; read-only gates and zero external requests verified.');
} finally {
  if(browser) await browser.close();
  await new Promise(resolve=>server.close(resolve));
}