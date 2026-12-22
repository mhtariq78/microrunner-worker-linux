'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('../../desktop/node_modules/playwright');
const origin = 'http://127.0.0.1:18798';

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.MR_GUI_BROWSER || undefined,
    headless: true, args: ['--disable-gpu'],
  });
  try {
    for (const viewport of [{width: 800, height: 600}, {width: 1024, height: 768}]) {
      const page = await browser.newPage({viewport});
      const errors = [], unexpected = [];
      page.on('pageerror', error => errors.push(String(error)));
      await page.route('**/*', route => {
        if (new URL(route.request().url()).origin === origin) return route.continue();
        unexpected.push(route.request().url());
        return route.abort();
      });
      await page.goto(origin, {waitUntil: 'domcontentloaded'});
      await page.getByText('Local snapshot', {exact: true}).waitFor();
      await page.keyboard.press('Tab');
      assert.equal(await page.locator(':focus').textContent(), 'Overview');
      await page.keyboard.press('Tab');
      assert.equal(await page.locator(':focus').textContent(), 'Podman');
      await page.keyboard.press('Enter');
      await page.getByRole('cell', {name: 'Not run', exact: true}).waitFor();
      assert.equal(await page.getByRole('button', {name: 'Podman'}).getAttribute('aria-current'), 'page');
      await page.getByRole('button', {name: 'Runtime setup', exact: true}).click();
      await page.getByRole('rowheader', {name: 'Prerequisites', exact: true}).waitFor();
      await page.getByRole('rowheader', {name: 'Word-to-PDF lab RAM suggestion', exact: true}).waitFor();
      await page.keyboard.press('Escape');
      assert.equal(await page.getByRole('dialog').count(), 0);
      assert.equal(await page.locator(':focus').textContent(), 'Runtime setup');
      await page.getByRole('button', {name: 'Details', exact: true}).focus();
      await page.keyboard.press('Enter');
      await page.getByRole('heading', {name: 'Podman details', exact: true}).waitFor();
      await page.getByRole('rowheader', {name: 'Internal health', exact: true}).waitFor();
      assert.equal(await page.locator(':focus').textContent(), 'Podman details');
      await page.getByRole('button', {name: 'Back to runtimes', exact: true}).click();
      assert.equal(await page.locator(':focus').textContent(), 'Details');
      await page.getByRole('button', {name: 'Recovery', exact: true}).click();
      await page.getByRole('rowheader', {name: 'Restore', exact: true}).waitFor();
      await page.getByText('Read-only recovery guidance', {exact: true}).waitFor();
      await page.getByRole('button', {name: 'System', exact: true}).click();
      await page.getByRole('rowheader', {name: 'Root volume free'}).waitFor();
      await page.getByRole('rowheader', {name: 'Network link status'}).waitFor();
      const plans = {default: null, configured: null};
      await page.getByRole('button', {name: 'Setup plan', exact: true}).click();
      const wizard = page.getByRole('dialog', {name: 'Appliance setup plan'});
      await wizard.getByRole('group', {name: 'Machine and runtime'}).waitFor();
      assert.equal(await page.locator(':focus').textContent(), 'Machine and runtime');
      assert.equal(await wizard.getByLabel('Planning RAM (MiB)').inputValue(), '1024');
      await wizard.getByRole('button', {name: 'Next'}).focus();
      await page.keyboard.press('Enter');
      await wizard.getByRole('group', {name: 'Network'}).waitFor();
      await wizard.getByRole('button', {name: 'Next'}).click();
      assert(await wizard.getByRole('checkbox', {name: /key-only/}).isDisabled());
      await wizard.getByRole('button', {name: 'Next'}).click();
      plans.default=JSON.parse(await wizard.getByLabel('Setup plan JSON').textContent());
      assert.equal(plans.default.network.link, 'none');
      assert.equal(plans.default.ssh.enabled, false);
      assert.equal(plans.default.runtime.opt_in, false);
      await wizard.getByRole('button', {name: 'Back'}).click();
      await wizard.getByRole('button', {name: 'Back'}).click();
      await wizard.getByRole('combobox', {name:'Link',exact:true}).selectOption('ethernet');
      await wizard.getByLabel('Interface', {exact:true}).fill('ens18');
      await wizard.getByRole('combobox', {name:'Address mode',exact:true}).selectOption('static');
      await wizard.getByRole('button', {name: 'Next'}).click();
      assert.equal(await wizard.getByRole('group', {name: 'Management SSH'}).count(), 0);
      await wizard.getByLabel('Address and prefix').fill('192.168.56.7/24');
      await wizard.getByLabel('Gateway (optional)').fill('192.168.56.1');
      await wizard.getByRole('button', {name: 'Next'}).click();
      await wizard.getByRole('checkbox', {name: /key-only/}).check();
      await wizard.getByLabel('Non-root operator').fill('operator');
      await wizard.getByLabel('Private management CIDR').fill('192.168.56.0/24');
      await wizard.getByRole('button', {name: 'Next'}).click();
      const d=page.waitForEvent('download');
      await wizard.getByRole('button', {name:'Download plan'}).click();
      const downloaded=await d;
      assert.equal(downloaded.suggestedFilename(),'microrunner-debian-setup-plan.json');
      plans.configured=JSON.parse(fs.readFileSync(await downloaded.path(),'utf8'));
      assert.deepEqual(plans.configured,JSON.parse(await wizard.getByLabel('Setup plan JSON').textContent()));
      assert.equal(plans.configured.network.address,'192.168.56.7/24');
      assert.equal(plans.configured.ssh.public_key_source,'operator-approved-key');
      assert.equal(plans.configured.runtime.opt_in,false);
      if(process.env.MR_LAB_PLAN_OUTPUT){
        for(const label of Object.keys(plans)){
          const file=path.join(process.env.MR_LAB_PLAN_OUTPUT,label+'-'+viewport.width+'.json');
          fs.writeFileSync(file,JSON.stringify(plans[label])+'\n',{flag:'wx'});
        }
      }
      await page.keyboard.press('Escape');
      await wizard.waitFor({state:'hidden'});
      assert.equal(await page.locator(':focus').textContent(),'Setup plan');
      for (const name of ['Services','Jobs','System Log']) {
        await page.getByRole('button', {name, exact: true}).click();
        await page.getByRole('heading', {name, exact: true}).waitFor();
        await page.getByText('Not connected to the Worker daemon.', {exact: true}).waitFor();
      }
      await page.getByRole('button', {name: 'Refresh', exact: true}).click();
      await page.getByText('Not connected to the Worker daemon.', {exact: true}).waitFor();
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
      assert.deepEqual(errors, []);
      assert.deepEqual(unexpected, []);
      await page.close();
      console.log('DEBIAN_GUI_BROWSER_PASS=' + viewport.width + 'x' + viewport.height);
    }
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
