const CSR = /^-----BEGIN CERTIFICATE REQUEST-----\n(?:[A-Za-z0-9+/]+\n)*[A-Za-z0-9+/]+={0,2}\n-----END CERTIFICATE REQUEST-----$/;
const FINGERPRINT = /^[0-9a-f]{64}$/;
const NONCE = /^[0-9a-f]{64}$/;
const clean = (value, limit) => typeof value === 'string' && value.length <= limit && !/[\x00-\x1f\x7f]/.test(value) && value.length > 0;

export function publicCsr(value) {
  if (typeof value !== 'string' || value.length > 16384) throw new Error('Choose one public PEM certificate request (up to 16 KiB).');
  const pem = value.trim().replace(/\r\n/g, '\n');
  if (!CSR.test(pem)) throw new Error('Choose only the public certificate request. Do not include any private key.');
  return pem + '\n';
}

export function createHttpsEnrollment(native, invoke) {
  const ask = (command, payload = {}) => {
    if (!native) throw new Error('Native Worker console required.');
    return invoke(command, payload);
  };
  return Object.freeze({
    async status() {
      const s = await ask('https_admin_enrollment_status');
      if (s?.schema !== 1 || s.state !== 'ready') return { state: 'unavailable', devices: [] };
      if (!clean(s.worker_id, 128) || !Array.isArray(s.devices) || s.devices.length > 512) throw new Error();
      const fingerprints = new Set();
      const devices = s.devices.map(({fingerprint, valid_until, state}) => {
        if (!FINGERPRINT.test(fingerprint) || fingerprints.has(fingerprint) ||
            !['active', 'revoked', 'expired'].includes(state) || !Number.isSafeInteger(valid_until) || valid_until < 0 || valid_until > 253402300799) throw new Error();
        fingerprints.add(fingerprint);
        return {fingerprint, valid_until, state};
      });
      return {state:'ready', worker_id:s.worker_id, can_manage:s.can_manage === true, devices};
    },
    async review(value, worker_id) {
      const result = await ask('https_admin_review_csr', {command:{public_csr_pem:publicCsr(value), worker_id}});
      if (result?.schema !== 1 || result.worker_id !== worker_id || !FINGERPRINT.test(result.csr_fingerprint) || !NONCE.test(result.review_nonce)) throw new Error();
      return {worker_id, csr_fingerprint:result.csr_fingerprint, review_nonce:result.review_nonce};
    },
    async approve(command) {
      const r = await ask('https_admin_approve_csr', {command});
      const pem = r?.public_certificate_pem;
      if (r?.schema !== 1 || r.worker_id !== command.worker_id || r.csr_fingerprint !== command.csr_fingerprint ||
          !FINGERPRINT.test(r.certificate_fingerprint) || typeof pem !== 'string' || pem.length > 16384 ||
          !/^-----BEGIN CERTIFICATE-----\n(?:[A-Za-z0-9+/]+\n)*[A-Za-z0-9+/]+={0,2}\n-----END CERTIFICATE-----\n?$/.test(pem)) throw new Error();
      return {public_certificate_pem:pem, certificate_fingerprint:r.certificate_fingerprint};
    },
    async revoke(worker_id, certificate_fingerprint) {
      const r = await ask('https_admin_revoke_device', {command:{worker_id, certificate_fingerprint}});
      if (r?.schema !== 1 || r.worker_id !== worker_id || r.certificate_fingerprint !== certificate_fingerprint || r.state !== 'revoked') throw new Error();
    },
  });
}
