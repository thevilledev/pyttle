//! What differs between the two flavors of pyttle in this crate; `pyttle_ffi::flavor` has the rest, and explains them.
//! This file holds nothing but the choice.

#[cfg(not(feature = "abi3t"))]
mod abi3;
#[cfg(feature = "abi3t")]
mod abi3t;
#[cfg(feature = "abi3t")]
pub use abi3t::{exec, export, refuse_init};
