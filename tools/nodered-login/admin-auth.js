// Node-RED editor and Admin API login. Installed next to settings.js by home_config/tools/nodered-login/nodered_login.py; do not edit the installed copy.
// admin-auth.json holds only hashes: the password (bcrypt) and the tools' key (sha256).
const fs = require('fs'), path = require('path'), crypto = require('crypto');
const d = JSON.parse(fs.readFileSync(path.join(__dirname, 'admin-auth.json'), 'utf8'));
module.exports = {
    type: 'credentials',
    sessionExpiryTime: 30 * 86400,
    users: [{ username: d.username, password: d.password, permissions: '*' }],
    tokens: async t => {
        const h = crypto.createHash('sha256').update(String(t)).digest();
        return crypto.timingSafeEqual(h, Buffer.from(d.token_sha256, 'hex')) ? { username: 'tools', permissions: '*' } : null;
    }
};
