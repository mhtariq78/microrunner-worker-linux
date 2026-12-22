
use serde::{Deserialize, Serialize};

const CAP: usize = 6000;

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields, default)]
pub struct OperatorProfile {
    pub worker_name: String, pub operator_name: String, pub email: String,
    pub phone: String, pub city: String, pub country: String,
    pub site: String, pub address: String,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Channel { pub name:String, pub service:String, pub url:String }

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TunnelChannels { pub provider:String, pub endpoint:String, pub channels:Vec<Channel> }

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PortableSettings {
    pub version:u8, pub profile:OperatorProfile,
    #[serde(default)] pub tunnels:Vec<TunnelChannels>,
}
impl Default for PortableSettings {
    fn default()->Self { Self{version:1,profile:OperatorProfile::default(),tunnels:vec![]} }
}
fn short(s:&str,n:usize)->bool {s.chars().count()<=n && !s.chars().any(char::is_control)}
fn url(s:&str)->bool {
    s.len()<=350 && short(s,350) && tauri::Url::parse(s).ok().is_some_and(|u|
        u.scheme()=="https" && u.host_str().is_some() && u.port().is_none() && u.username().is_empty()
        && u.password().is_none() && u.query().is_none() && u.fragment().is_none())
}
impl PortableSettings {
    fn validate(&self)->Result<(),String>{
        let p=&self.profile;
        for (s,n) in [(&p.worker_name,96),(&p.operator_name,96),(&p.email,254),(&p.phone,48),
                      (&p.city,80),(&p.country,80),(&p.site,96),(&p.address,400)] {
            if !short(s,n) {return Err("A profile field is too long or contains a control character.".into())}
        }
        if self.version!=1 || self.tunnels.len()>8 {return Err("Unsupported Worker settings format.".into())}
        let mut profiles=std::collections::BTreeSet::new();
        for t in &self.tunnels {
            if !matches!(t.provider.as_str(),"cloudflare"|"tailscale_funnel") || !url(&t.endpoint)
                || !profiles.insert((&t.provider,&t.endpoint)) || t.channels.len()>16 {
                return Err("Invalid or duplicate tunnel settings.".into());
            }
            let mut routes=std::collections::BTreeSet::new();
            for c in &t.channels {
                if c.name.trim().is_empty() || !short(&c.name,64)
                    || c.service.is_empty() || c.service.len()>64
                    || !c.service.bytes().all(|b|b.is_ascii_lowercase()||b.is_ascii_digit()||b==b'-'||b==b'_')
                    || !routes.insert((&c.service,&c.url)) || !url(&c.url) {
                    return Err("Invalid or duplicate service channel.".into());
                }
            }
        }
        Ok(())
    }
    pub fn encode(&self)->Result<Vec<u8>,String> {
        self.validate()?;
        let data=serde_json::to_vec(self).map_err(|_|"Could not encode Worker settings.")?;
        if data.len()>CAP{return Err("The settings file is too large.".into())}
        Ok(data)
    }
    pub fn decode(data:&[u8])->Result<Self,String>{
        if data.len()>CAP{return Err("The settings file is too large.".into())}
        let doc:Self=serde_json::from_slice(data).map_err(|_|"Not a supported Worker settings file.")?;
        doc.validate()?;
        Ok(doc)
    }
}
