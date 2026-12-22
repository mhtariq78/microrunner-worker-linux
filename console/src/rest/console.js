'use strict';
const buttons = [...document.querySelectorAll('[data-view]')];
const rows = document.querySelector('tbody');
const table = document.querySelector('table');
const setup = document.getElementById('runtime-setup');
const firstBoot = document.getElementById('first-boot-plan');
const details = document.getElementById('runtime-details');
const detailsTab = document.getElementById('details-tab');
const runtimeBack = document.getElementById('runtime-back');
const dialog = document.querySelector('dialog');
const setupNotice = document.getElementById('setup-notice');
const setupTable = document.getElementById('setup-table');
const notice = document.querySelector('#notice');
let view = 'status', requestId = 0;
const tri = value => value === true ? 'Detected' : value === false ? 'Not detected' : 'Not reported';
const qualification = q => q === 'not_run' ? 'Not run' : 'Not reported';
function showRows(body, values) {
    for (const [label, value] of values) {
        const row = body.insertRow();
        const cell = document.createElement('th');
        cell.scope = 'row'; cell.textContent = label;
        row.append(cell);
        row.insertCell().textContent = value ?? 'Not reported';
    }
}
async function update(next) {
    view = next;
    setup.hidden = !['runtime', 'runtime-details'].includes(next);
    details.hidden = next !== 'runtime';
    firstBoot.hidden = next !== 'system';
    detailsTab.hidden = next !== 'runtime-details';
    runtimeBack.hidden = next !== 'runtime-details';
    const id = ++requestId;
    document.querySelector('#title').textContent = buttons.find(b => b.dataset.view === next).textContent;
    buttons.forEach(b => b.dataset.view === next ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current'));
    table.hidden = true;
    rows.replaceChildren();
    notice.textContent = 'Reading local diagnostics…';
    try {
        if (next === 'recovery') {
            showRows(rows, [
                ['Local recovery', 'Use the text console to check system health, storage and connectivity.'],
                ['Remote recovery', 'SSH is optional. Use an existing authorized management connection and forward the loopback dashboard. This screen cannot enable SSH.'],
                ['Settings backup', 'Use the operator CLI to export known settings to a new private directory on a local or already-mounted backup volume.'],
                ['Restore', 'Preview the backup first, then stage it to a new private directory. This does not apply settings or change eligibility.'],
              ]);
            table.hidden = false;
            notice.textContent = 'Read-only recovery guidance';
            return;
        }
        const apiView = next === 'runtime-details' ? 'runtime' : next;
        const response = await fetch('/api/v1/' + apiView, {cache: 'no-store'});
        if (!response.ok) throw Error('Status unavailable');
        const data = await response.json();
        if (id !== requestId) return;
        const entries = next === 'status' ? [['Host', data.health?.local ?? 'Not reported'], ['Kamaji', data.pairing?.status ?? 'Not reported']]
            : next === 'runtime' ? [['Podman', tri(data.podman_detected)], ['Qualification', qualification(data.qualification)]]
            : next === 'runtime-details' ? [
                ['Environment', data.environment],
                ['Podman binary', tri(data.podman_detected)],
                ['cgroup v2', tri(data.cgroup_v2)],
                ['Qualification', qualification(data.qualification)],
                ['Internal health', 'No Worker runtime connection. Health is not measured.'],
                ['Workload', 'No runtime job feed. Workload is not measured.'],
                ['Live resources', 'Podman usage is not measured. The System tab shows host readings only.'],
              ]
            : next === 'system' ? [
                ['CPU threads', data.cpu_threads],
                ['Load (1/5/15 min)', data.load_average?.join(' / ')],
                ['RAM (available / total)', data.memory ? data.memory.available_mib + ' / ' + data.memory.total_mib + ' MiB' : null],
                ['Root volume free', data.root_filesystem ? (data.root_filesystem.available_bytes / 1073741824).toFixed(2) + ' GiB' : null],
                ['Network link status', data.interfaces?.map(i => i.name + ': ' + i.link).join(', ') || null],
              ] : [];
        showRows(rows, entries);
        table.hidden = !entries.length;
        notice.textContent = entries.length ? 'Local snapshot' : 'Not connected to the Worker daemon.';
    } catch {
        if (id === requestId) notice.textContent = 'Local status unavailable. Use the text console for recovery.';
    }
}
buttons.forEach(b => b.addEventListener('click', () => update(b.dataset.view)));
details.addEventListener('click', () => { update('runtime-details'); detailsTab.focus(); });
runtimeBack.addEventListener('click', () => { update('runtime'); details.focus(); });
document.querySelector('#refresh').addEventListener('click', () => update(view));
update(view);

let setupRequest = 0;
dialog.addEventListener('close', () => { setupRequest++; setup.focus(); });
setup.addEventListener('click', async () => {
    const id = ++setupRequest;
    const body = setupTable.tBodies[0];
    body.replaceChildren();
    setupTable.hidden = true;
    setupNotice.textContent = 'Reading prerequisites…';
    dialog.showModal();
    try {
        const response = await fetch('/api/v1/setup', {cache: 'no-store'});
        if (!response.ok) throw Error('Setup unavailable');
        const data = await response.json();
        if (id !== setupRequest) return;
        const entries = [
                ['Prerequisites', ({podman_not_detected:'Rootless Podman not detected. Check the Debian package and setup guide.', cgroup_v2_not_detected:'cgroup v2 not detected. Check kernel and systemd configuration.', memory_not_measured:'Memory could not be measured.', below_baseline:'Total RAM is below the 1 GiB planning floor.', insufficient_available_memory:'Less than 1 GiB is currently available. Free memory or increase the VM allocation before qualifying Podman.', detected_not_qualified:'Detected. Runtime and service qualification have not run.'})[data.status]],
                ['Base RAM planning floor', data.planning_baseline_mib + ' MiB available'],
                ['Current RAM (available / total)', data.host_memory ? data.host_memory.available_mib + ' / ' + data.host_memory.total_mib + ' MiB' : null],
                ['Word-to-PDF lab RAM suggestion', (data.word_pdf_lab_suggested_mib / 1024) + ' GiB (not a deployment minimum)'],
                ['Measured Debian Word prewarm', data.word_pdf_native_sample_prewarm_mib + ' MiB peak in the offline lab'],
              ];
        for (const [label, value] of entries) {
            const row = body.insertRow();
            const cell = document.createElement('th');
            cell.scope = 'row'; cell.textContent = label;
            row.append(cell);
            row.insertCell().textContent = value ?? 'Not reported';
        }
        setupNotice.textContent = 'Local setup preview';
        setupTable.hidden = false;
    } catch {
        if (id === setupRequest) setupNotice.textContent = 'Runtime setup snapshot unavailable.';
    }
});
const wizard = document.getElementById('first-boot-dialog');
const wizardForm = document.getElementById('wizard-form');
const wizardSteps = [...wizardForm.querySelectorAll('[data-wizard-step]')];
const ctl = id => document.getElementById(id);
const get = id => ctl(id).value.trim();
let wizardStep=0;

function planVisibility() {
    const link=get('plan-link'), connected=link!=='none';
    const staticLink=connected && get('plan-address-mode')==='static';
    const ssh=ctl('plan-ssh');
    ssh.disabled=!connected;
    if (!connected) ssh.checked=false;
    for (const [field, visible, required] of [
        ['iface',connected,true],['address-mode',connected,false],
        ['address',staticLink,true],['gateway',staticLink,false],
        ['operator',ssh.checked,true],['cidr',ssh.checked,true],
    ]) {
        ctl('plan-'+field+'-row').hidden=!visible;
        ctl('plan-'+field).disabled=!visible;
        ctl('plan-'+field).required=visible && required;
    }
    ctl('plan-wifi-note').hidden=link!=='wifi';
}
function planData() {
    const link=get('plan-link'), enabled=link!=='none' && ctl('plan-ssh').checked;
    const addressMode=link==='none'?'none':get('plan-address-mode');
    return {schema:1,machine:get('plan-machine'),presentation:get('plan-display'),
        runtime:{opt_in:ctl('plan-podman').checked,planning_memory_mib:ctl('plan-ram').valueAsNumber,
            disk_reserve_mib:ctl('plan-disk').valueAsNumber,cache_limit_mib:ctl('plan-cache').valueAsNumber},
        network:{link,interface:link==='none'?null:get('plan-iface'),address_mode:addressMode,
            address:addressMode==='static'?get('plan-address'):null,
            gateway:addressMode==='static'?get('plan-gateway')||null:null,
            credential_source:link==='wifi'?'os-protected-profile':'none'},
        ssh:{enabled,username:enabled?get('plan-operator'):null,
            management_cidr:enabled?get('plan-cidr'):null,public_key_source:enabled?'operator-approved-key':null}};
}
function showWizard(next) {
    wizardStep=next;
    wizardSteps.forEach((pane,i)=>{pane.hidden=i!==next;pane.disabled=i!==next;});
    ctl('wizard-progress').textContent='Step '+(next+1)+' of '+wizardSteps.length;
    ctl('wizard-back').hidden=next===0;
    ctl('wizard-next').hidden=next>=wizardSteps.length-1;
    ctl('wizard-download').hidden=next!==wizardSteps.length-1;
    if(next===wizardSteps.length-1) ctl('plan-preview').textContent=JSON.stringify(planData(),null,2);
    planVisibility();
    wizardSteps[next].querySelector('legend').focus();
}
firstBoot.addEventListener('click',()=>{wizardForm.reset();wizard.showModal();showWizard(0);});
wizardForm.addEventListener('submit',event=>{
    event.preventDefault();
    if(wizardStep<wizardSteps.length-1) showWizard(wizardStep+1);
});
wizardForm.addEventListener('change',planVisibility);
ctl('wizard-back').addEventListener('click',()=>{if(wizardStep>0) showWizard(wizardStep-1);});
ctl('wizard-close').addEventListener('click',()=>wizard.close());
wizard.addEventListener('close',()=>firstBoot.focus());
ctl('wizard-download').addEventListener('click',()=>{
    if(wizardStep!==wizardSteps.length-1) return;
    const url=URL.createObjectURL(new Blob([JSON.stringify(planData(),null,2)+'\n'],{type:'application/json'}));
    const link=document.createElement('a');
    link.href=url;link.download='microrunner-debian-setup-plan.json';
    link.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
});
