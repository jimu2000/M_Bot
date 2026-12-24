//! M.Bot pure-logic modules. No execution, no network, no filesystem
//! side effects beyond caller-supplied text. Behaviour mirrors the
//! public Python implementation (VERSION 3.8, MIT) where one exists;
//! see REPORT.md for the mapping and known gaps.
pub mod dd;
pub mod instance;
pub mod logparse;
pub mod version;
