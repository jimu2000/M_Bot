//! dd-decision-core: pure DD reinstall decision logic, NO execution.
//! Mirrors spec/dd_reference.py extracted from M_Bot oci/dd_init.py.
//! JSON stdin -> JSON stdout, schema v1, std-only. Parse/schema error:
//! {"schema_version":1,"ok":false,"error":...} + exit 2 (Python fallback).
//! Hard protection: target ending .160/.121 refuses DD; .121 never delete.
use std::collections::BTreeMap;
use std::io::Read;
use std::process::ExitCode;
pub const SCHEMA_VERSION: i64 = 1;
enum Json {
    Null,
    Bool(bool),
    Num(f64, String), // value + raw literal (for integer checks)
    Str(String),
    Arr(Vec<Json>),
    Obj(BTreeMap<String, Json>),
}

struct Parser<'a> {
    b: &'a [u8],
    i: usize,
}

impl<'a> Parser<'a> {
    fn err(&self, msg: &str) -> String {
        format!("json parse error at byte {}: {}", self.i, msg)
    }
    fn ws(&mut self) {
        while self.i < self.b.len() && matches!(self.b[self.i], b' ' | b'\t' | b'\n' | b'\r') {
            self.i += 1;
        }
    }
    fn peek(&self) -> Option<u8> {
        self.b.get(self.i).copied()
    }
    fn value(&mut self, depth: usize) -> Result<Json, String> {
        if depth > 64 {
            return Err(self.err("nesting too deep"));
        }
        self.ws();
        match self.peek() {
            Some(b'{') => self.object(depth),
            Some(b'[') => self.array(depth),
            Some(b'"') => Ok(Json::Str(self.string()?)),
            Some(b't') => self.lit("true", Json::Bool(true)),
            Some(b'f') => self.lit("false", Json::Bool(false)),
            Some(b'n') => self.lit("null", Json::Null),
            Some(b'-') | Some(b'0'..=b'9') => self.number(),
            _ => Err(self.err("unexpected character")),
        }
    }
    fn lit(&mut self, s: &str, v: Json) -> Result<Json, String> {
        if self.b[self.i..].starts_with(s.as_bytes()) {
            self.i += s.len();
            Ok(v)
        } else {
            Err(self.err("invalid literal"))
        }
    }
    fn object(&mut self, depth: usize) -> Result<Json, String> {
        self.i += 1; // {
        let mut map = BTreeMap::new();
        self.ws();
        if self.peek() == Some(b'}') {
            self.i += 1;
            return Ok(Json::Obj(map));
        }
        loop {
            self.ws();
            if self.peek() != Some(b'"') {
                return Err(self.err("expected object key string"));
            }
            let key = self.string()?;
            self.ws();
            if self.peek() != Some(b':') {
                return Err(self.err("expected ':'"));
            }
            self.i += 1;
            let val = self.value(depth + 1)?;
            if map.insert(key.clone(), val).is_some() {
                return Err(format!("json parse error: duplicate key {:?}", key));
            }
            self.ws();
            match self.peek() {
                Some(b',') => self.i += 1,
                Some(b'}') => {
                    self.i += 1;
                    return Ok(Json::Obj(map));
                }
                _ => return Err(self.err("expected ',' or '}'")),
            }
        }
    }
    fn array(&mut self, depth: usize) -> Result<Json, String> {
        self.i += 1; // [
        let mut out = Vec::new();
        self.ws();
        if self.peek() == Some(b']') {
            self.i += 1;
            return Ok(Json::Arr(out));
        }
        loop {
            out.push(self.value(depth + 1)?);
            self.ws();
            match self.peek() {
                Some(b',') => self.i += 1,
                Some(b']') => {
                    self.i += 1;
                    return Ok(Json::Arr(out));
                }
                _ => return Err(self.err("expected ',' or ']'")),
            }
        }
    }
    fn hex4(&mut self) -> Result<u32, String> {
        if self.i + 4 > self.b.len() {
            return Err(self.err("truncated \\u escape"));
        }
        let s = std::str::from_utf8(&self.b[self.i..self.i + 4])
            .map_err(|_| self.err("invalid \\u escape"))?;
        let v = u32::from_str_radix(s, 16).map_err(|_| self.err("invalid \\u escape"))?;
        self.i += 4;
        Ok(v)
    }
    fn string(&mut self) -> Result<String, String> {
        self.i += 1; // opening quote
        let mut out = String::new();
        loop {
            let c = self.peek().ok_or_else(|| self.err("unterminated string"))?;
            match c {
                b'"' => {
                    self.i += 1;
                    return Ok(out);
                }
                b'\\' => {
                    self.i += 1;
                    let e = self.peek().ok_or_else(|| self.err("unterminated escape"))?;
                    self.i += 1;
                    match e {
                        b'"' => out.push('"'),
                        b'\\' => out.push('\\'),
                        b'/' => out.push('/'),
                        b'b' => out.push('\u{0008}'),
                        b'f' => out.push('\u{000c}'),
                        b'n' => out.push('\n'),
                        b'r' => out.push('\r'),
                        b't' => out.push('\t'),
                        b'u' => {
                            let hi = self.hex4()?;
                            if (0xD800..0xDC00).contains(&hi) {
                                if self.b[self.i..].starts_with(b"\\u") {
                                    self.i += 2;
                                    let lo = self.hex4()?;
                                    if !(0xDC00..0xE000).contains(&lo) {
                                        return Err(self.err("invalid surrogate pair"));
                                    }
                                    let cp = 0x10000 + ((hi - 0xD800) << 10) + (lo - 0xDC00);
                                    out.push(char::from_u32(cp)
                                        .ok_or_else(|| self.err("invalid code point"))?);
                                } else {
                                    return Err(self.err("lone high surrogate"));
                                }
                            } else if (0xDC00..0xE000).contains(&hi) {
                                return Err(self.err("lone low surrogate"));
                            } else {
                                out.push(char::from_u32(hi)
                                    .ok_or_else(|| self.err("invalid code point"))?);
                            }
                        }
                        _ => return Err(self.err("invalid escape")),
                    }
                }
                0x00..=0x1F => return Err(self.err("control character in string")),
                _ => {
                    // Copy one UTF-8 scalar; input was validated as UTF-8.
                    let rest = std::str::from_utf8(&self.b[self.i..])
                        .map_err(|_| self.err("invalid utf-8"))?;
                    let ch = rest.chars().next().unwrap();
                    out.push(ch);
                    self.i += ch.len_utf8();
                }
            }
        }
    }
    fn number(&mut self) -> Result<Json, String> {
        let start = self.i;
        if self.peek() == Some(b'-') {
            self.i += 1;
        }
        match self.peek() {
            Some(b'0') => self.i += 1,
            Some(b'1'..=b'9') => {
                while matches!(self.peek(), Some(b'0'..=b'9')) {
                    self.i += 1;
                }
            }
            _ => return Err(self.err("invalid number")),
        }
        if self.peek() == Some(b'.') {
            self.i += 1;
            if !matches!(self.peek(), Some(b'0'..=b'9')) {
                return Err(self.err("invalid number fraction"));
            }
            while matches!(self.peek(), Some(b'0'..=b'9')) {
                self.i += 1;
            }
        }
        if matches!(self.peek(), Some(b'e') | Some(b'E')) {
            self.i += 1;
            if matches!(self.peek(), Some(b'+') | Some(b'-')) {
                self.i += 1;
            }
            if !matches!(self.peek(), Some(b'0'..=b'9')) {
                return Err(self.err("invalid number exponent"));
            }
            while matches!(self.peek(), Some(b'0'..=b'9')) {
                self.i += 1;
            }
        }
        let raw = std::str::from_utf8(&self.b[start..self.i]).unwrap().to_string();
        let v: f64 = raw.parse().map_err(|_| self.err("number out of range"))?;
        if !v.is_finite() {
            return Err(self.err("number not finite"));
        }
        Ok(Json::Num(v, raw))
    }
}

fn parse_json(text: &str) -> Result<Json, String> {
    let mut p = Parser { b: text.as_bytes(), i: 0 };
    let v = p.value(0)?;
    p.ws();
    if p.i != p.b.len() {
        return Err(p.err("trailing content after JSON value"));
    }
    Ok(v)
}

fn esc(s: &str, out: &mut String) {
    out.push('"');
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
}


// -------------------------------------------------------------- schema


fn get<'a>(o:&'a BTreeMap<String,Json>,k:&str)->Option<&'a Json>{o.get(k)}
fn s(o:&BTreeMap<String,Json>,k:&str,d:&str)->Result<String,String>{match get(o,k){None=>Ok(d.into()),Some(Json::Str(v))=>Ok(v.clone()),Some(Json::Num(_,r)) if k=="version"=>Ok(r.clone()),Some(_)=>Err(format!("schema error: field {:?} must be a string",k))}}
fn b(o:&BTreeMap<String,Json>,k:&str,d:bool)->Result<bool,String>{match get(o,k){None=>Ok(d),Some(Json::Bool(v))=>Ok(*v),Some(_)=>Err(format!("schema error: field {:?} must be a boolean",k))}}
fn i(o:&BTreeMap<String,Json>,k:&str,d:i64)->Result<i64,String>{match get(o,k){None=>Ok(d),Some(Json::Num(_,r))=>r.parse::<i64>().map_err(|_|format!("schema error: field {:?} must be an integer",k)),Some(_)=>Err(format!("schema error: field {:?} must be an integer",k))}}
fn f(o:&BTreeMap<String,Json>,k:&str,d:f64)->Result<f64,String>{match get(o,k){None=>Ok(d),Some(Json::Num(v,_)) if v.is_finite()=>Ok(*v),Some(_)=>Err(format!("schema error: field {:?} must be a finite number",k))}}
fn q(v:&str)->String{let mut o=String::new();esc(v,&mut o);o}
fn qo(v:Option<&str>)->String{match v{Some(x)=>q(x),None=>"null".into()}}

fn run(text:&str)->Result<String,String>{
 let v=parse_json(text)?;
 let o=match &v{Json::Obj(m)=>m,_=>return Err("schema error: top level must be an object".into())};
 if i(o,"schema_version",0)?!=1{return Err("schema error: schema_version must be 1".into());}
 let action=s(o,"action","dd")?;
 let target=s(o,"target_ip","")?.trim().to_string();
 let mut protected:Vec<String>=vec![];
 if let Some(p)=get(o,"protected_ips"){match p{Json::Arr(a)=>{for x in a{match x{Json::Str(t)=>protected.push(t.trim().into()),_=>return Err("schema error: protected_ips must be strings".into())}}},_=>return Err("schema error: protected_ips must be an array".into())}}
 let mut reasons:Vec<&str>=vec![];
 if action!="dd"&&action!="delete"{reasons.push("unsupported_action");}
 if target.is_empty(){reasons.push("missing_target");}
 let last=target.rsplit('.').next().unwrap_or("");
 if !target.is_empty()&&(protected.iter().any(|x|x==&target)||last=="160"||last=="121"){reasons.push("protected_target");}
 if action=="delete"&&last=="121"{reasons.push("never_delete_121");}
 if action=="dd"&&!b(o,"dd_enabled",true)?{reasons.push("dd_disabled");}
 let os=s(o,"os","debian")?.trim().to_lowercase();
 let version=s(o,"version","13")?.trim().to_string();
 if action=="dd"&&!(os=="debian"&&version=="13"){reasons.push("unsupported_image");}
 let arch_raw=s(o,"arch","x86_64")?.trim().to_lowercase();
 let arch=match arch_raw.as_str(){"aarch64"|"arm64"=>Some("arm64"),"x86_64"|"amd64"=>Some("amd64"),_=>None};
 if action=="dd"&&arch.is_none(){reasons.push("unsupported_arch");}
 let mut port:i64=16789;
 match get(o,"ssh_port"){None|Some(Json::Null)=>{},Some(Json::Str(t)) if t.trim().is_empty()=>{},
  Some(Json::Str(t))=>{match t.trim().parse::<i64>(){Ok(p) if (1..=65535).contains(&p)=>port=p,_=>{reasons.push("invalid_ssh_port");port=0;}}}
  Some(Json::Num(_,r))=>{match r.parse::<i64>(){Ok(p) if (1..=65535).contains(&p)=>port=p,_=>{reasons.push("invalid_ssh_port");port=0;}}}
  Some(_)=>{reasons.push("invalid_ssh_port");port=0;}}
 let mut swap=i(o,"swap_mb",1024)?;
 if !(0..=4096).contains(&swap){reasons.push("invalid_swap");swap=0;}
 let mut disk=f(o,"disk_gb",50.0)?;
 if disk<8.0{reasons.push("disk_too_small");disk=0.0;}
 if disk>0.0&&(swap as f64)*2.0>=disk*1024.0{reasons.push("swap_too_large");}
 for k in ["kernel_bytes","initrd_bytes"]{if let Some(x)=get(o,k){if !matches!(x,Json::Null){let bad=match x{Json::Num(_,r)=>r.parse::<i64>().map(|n|n<10485760).unwrap_or(true),_=>true};if bad{reasons.push("installer_too_small");break;}}}}
 let region=s(o,"region","")?.trim().to_lowercase();
 let mirror=if region=="us-sanjose-1"{Some("http://mirrors.ocf.berkeley.edu/debian")}else{None};
 let sums=if mirror.is_some(){"https://mirrors.ocf.berkeley.edu/debian"}else{"https://deb.debian.org/debian"};
 let mut phase=s(o,"phase","plan")?;
 let (limit,poll)=match phase.as_str(){"plan"=>(0,0),"trigger"=>(600,15),"dd_wait"=>(1800,10),"init"=>(3600,10),"ipv6"=>(300,15),_=>{reasons.push("unsupported_phase");phase="plan".into();(0,0)}};
 let mut elapsed=i(o,"elapsed_sec",0)?;
 if elapsed<0{reasons.push("invalid_elapsed");elapsed=0;}
 let state=if phase=="plan"{"planned"}else if elapsed>=limit{"timed_out"}else{"waiting"};
 if state=="timed_out"{reasons.push("phase_timed_out");}
 let root=if disk>0.0{(disk*1024.0) as i64-512-swap}else{0};
 let remaining=if limit>0{std::cmp::max(0,limit-elapsed)}else{0};
 let rs=reasons.iter().map(|r|q(r)).collect::<Vec<_>>().join(",");
 Ok(format!("{{\"schema_version\":1,\"ok\":true,\"decision\":{},\"action\":{},\"reasons\":[{}],\"plan\":{{\"image\":\"debian-13\",\"codename\":\"trixie\",\"arch\":{},\"mirror\":{},\"sums_base\":{},\"ssh_port\":{},\"boot_mb\":512,\"swap_mb\":{},\"root_mb\":{},\"ipv6_mode\":{},\"installer_min_kernel_bytes\":10485760,\"installer_min_initrd_bytes\":10485760}},\"timeout\":{{\"phase\":{},\"limit_sec\":{},\"poll_sec\":{},\"elapsed_sec\":{},\"remaining_sec\":{},\"state\":{}}}}}",
  q(if reasons.is_empty(){"allow"}else{"refuse"}),q(&action),rs,qo(arch),qo(mirror),q(sums),port,swap,root,
  q(if b(o,"enable_ipv6",false)?{"delayed_auto"}else{"disabled"}),q(&phase),limit,poll,elapsed,remaining,q(state)))
}
fn main()->ExitCode{
 let mut text=String::new();
 // stdin cap 1 MiB: oversized input is a schema error, Python falls back.
 if std::io::Read::take(&mut std::io::stdin(), 1024*1024+1).read_to_string(&mut text).is_err(){eprintln!("read stdin failed");return ExitCode::from(2);}
 if text.len()>1024*1024{let e="schema error: stdin exceeds 1 MiB limit";println!("{{\"schema_version\":1,\"ok\":false,\"error\":{}}}",q(e));eprintln!("{}",e);return ExitCode::from(2);}
 match run(&text){Ok(out)=>{println!("{}",out);ExitCode::SUCCESS}
  Err(e)=>{println!("{{\"schema_version\":1,\"ok\":false,\"error\":{}}}",q(&e));eprintln!("{}",e);ExitCode::from(2)}}
}
