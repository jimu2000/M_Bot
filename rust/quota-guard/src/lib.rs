//! Pure quota admission: no I/O, no execution. Caller enforces decision.
#[derive(Debug,PartialEq,Eq)]
pub struct Decision{pub action:&'static str,pub reason:String,pub max_permille:i64,pub headroom:(i64,i64,i64)}
#[allow(clippy::too_many_arguments)]
pub fn decide(uo:i64,ro:i64,lo:i64,um:i64,rm:i64,lm:i64,uv:i64,rv:i64,lv:i64)->Decision{
 let heads=(lo.saturating_sub(uo).saturating_sub(ro),lm.saturating_sub(um).saturating_sub(rm),lv.saturating_sub(uv).saturating_sub(rv));
 if [uo,ro,lo,um,rm,lm,uv,rv,lv].iter().any(|v|*v<0)||lo<=0||lm<=0||lv<=0{
   return Decision{action:"deny",reason:"invalid_input".into(),max_permille:0,headroom:heads};}
 if ro==0&&rm==0&&rv==0{
   return Decision{action:"deny",reason:"empty_request".into(),max_permille:0,headroom:(lo.saturating_sub(uo),lm.saturating_sub(um),lv.saturating_sub(uv))};}
 let after=[(uo as i128+ro as i128,lo as i128,"ocpu"),(um as i128+rm as i128,lm as i128,"memory"),(uv as i128+rv as i128,lv as i128,"volume")];
 let permille=after.iter().map(|(a,l,_)|a*1000/l).max().unwrap_or(0).min(i64::MAX as i128) as i64;
 for (a,l,name) in after{ if a>l{return Decision{action:"deny",reason:format!("quota_exceeded_{name}"),max_permille:permille,headroom:heads};}}
 if permille>=900{return Decision{action:"warn_allow",reason:"near_limit".into(),max_permille:permille,headroom:heads};}
 if permille>=750{return Decision{action:"warn_allow",reason:"approaching_limit".into(),max_permille:permille,headroom:heads};}
 Decision{action:"allow",reason:"within_quota".into(),max_permille:permille,headroom:heads}
}
#[cfg(test)]mod tests{use super::*;
 #[test]fn allow(){assert_eq!(decide(0,1000,4000,0,6144,24576,0,50,200).action,"allow");}
 #[test]fn deny_ocpu(){assert_eq!(decide(3000,2000,4000,0,1,24576,0,1,200).reason,"quota_exceeded_ocpu");}
 #[test]fn warn(){assert_eq!(decide(3000,700,4000,0,1,24576,0,1,200).reason,"near_limit");}
 #[test]fn invalid(){assert_eq!(decide(-1,1,4,0,1,10,0,1,10).reason,"invalid_input");}
}
