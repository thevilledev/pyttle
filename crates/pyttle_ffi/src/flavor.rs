//! The two flavors of pyttle, one file each with the same names: `abi3` (every regular CPython from 3.11 on, one thread
//! at a time under the GIL) and `abi3t` (CPython 3.15 and later, regular or free-threaded). The tools choose with the
//! feature `abi3t` (`tools/pyext.py --abi`). This is a `.rs` file because Rattle reads `cfg(feature = ..)` only there; it
//! holds nothing but the choice. The files below it start with `#![dialect(Rust)]`, which they would not inherit from it.

#[cfg(not(feature = "abi3t"))]
mod abi3;
#[cfg(feature = "abi3t")]
mod abi3t;
#[cfg(feature = "abi3t")]
mod api_abi3t;

#[cfg(not(feature = "abi3t"))]
pub use abi3::*;
#[cfg(feature = "abi3t")]
pub use abi3t::*;
#[cfg(feature = "abi3t")]
pub use api_abi3t::*;
