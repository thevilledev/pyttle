//! What pydemo does differently in the two flavors. A `.rs` file, because Rattle reads `cfg(feature = ..)` only there.

use pyttle::{PyByteArray, PyResult};

/// The flavor that this file was built for.
#[cfg(not(feature = "abi3t"))]
pub const NAME: &str = "abi3";
#[cfg(feature = "abi3t")]
pub const NAME: &str = "abi3t";

/// Sets each byte to its index modulo 256.
#[cfg(not(feature = "abi3t"))]
pub fn count_up(array: &mut PyByteArray) -> PyResult<()> {
    for (index, byte) in array.as_mut_bytes().iter_mut().enumerate() {
        *byte = (index % 256) as u8;
    }
    Ok(())
}

#[cfg(feature = "abi3t")]
pub fn count_up(array: &mut PyByteArray) -> PyResult<()> {
    let counted: Vec<u8> = (0..array.len()).map(|index| (index % 256) as u8).collect();
    array.write(0, &counted)
}
