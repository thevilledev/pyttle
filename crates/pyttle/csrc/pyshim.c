#define Py_LIMITED_API 0x030B0000
/* pyshim.c - the only C in a pyttle extension. Compiled into the image (Rattle build) or
 * linked into the cdylib (shadow build). Everything here needs a data symbol, a macro, a struct
 * layout that only the headers know, or a genuine C function address. The define above must stay the
 * first line: without it the object is not abi3. Exactly the pytl_* functions below are exported. */
#include <Python.h>
#if PY_VERSION_HEX < 0x030C0000
#include <structmember.h>   /* PyMemberDef; Python.h has it from 3.12 on */
#endif
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* ---- layouts that the Rattle side mirrors with #[repr(C)] ---- */
typedef struct {
    PyObject_HEAD
    void *payload;        /* Box<T> of the Rattle value, or NULL */
    Py_ssize_t borrow;    /* 0 free, >0 shared borrows, -1 exclusive */
    PyObject *weaklist;   /* used only when the class has `weakref` */
    PyObject *dict;       /* used only when the class has `dict` */
} PytlInstance;

_Static_assert(sizeof(PyObject) == 16, "pyttle needs the default (GIL) object header");
_Static_assert(offsetof(PyObject, ob_type) == 8, "ob_type offset");
_Static_assert(sizeof(PytlInstance) == 48, "instance layout");
_Static_assert(offsetof(PytlInstance, payload) == 16, "payload offset");
_Static_assert(offsetof(PytlInstance, weaklist) == 32, "weaklist offset");
_Static_assert(offsetof(PytlInstance, dict) == 40, "dict offset");
_Static_assert(sizeof(Py_buffer) == 80, "Py_buffer layout");
_Static_assert(offsetof(Py_buffer, format) == 40, "Py_buffer.format");
_Static_assert(offsetof(Py_buffer, internal) == 72, "Py_buffer.internal");
_Static_assert(sizeof(PyMethodDef) == 32, "PyMethodDef");
_Static_assert(sizeof(PyGetSetDef) == 40, "PyGetSetDef");
_Static_assert(sizeof(PyMemberDef) == 40, "PyMemberDef");
_Static_assert(sizeof(PyType_Slot) == 16, "PyType_Slot");
_Static_assert(sizeof(PyType_Spec) == 32, "PyType_Spec");
_Static_assert(sizeof(Py_ssize_t) == 8 && sizeof(long) == 8 && sizeof(void *) == 8, "LP64");

/* ---- singletons, exception types, builtin types (data symbols or macros) ---- */
PyObject *pytl_const(int which) {
    switch (which) {
    case 0: return Py_None;
    case 1: return Py_True;
    case 2: return Py_False;
    case 3: return Py_NotImplemented;
    case 4: return Py_Ellipsis;
    default: return NULL;
    }
}

PyObject *pytl_exc(int which) {
    switch (which) {
    case 0: return PyExc_BaseException;
    case 1: return PyExc_Exception;
    case 2: return PyExc_TypeError;
    case 3: return PyExc_ValueError;
    case 4: return PyExc_RuntimeError;
    case 5: return PyExc_IndexError;
    case 6: return PyExc_KeyError;
    case 7: return PyExc_AttributeError;
    case 8: return PyExc_OverflowError;
    case 9: return PyExc_ZeroDivisionError;
    case 10: return PyExc_NotImplementedError;
    case 11: return PyExc_OSError;
    case 12: return PyExc_MemoryError;
    case 13: return PyExc_SystemError;
    case 14: return PyExc_StopIteration;
    case 15: return PyExc_BufferError;
    case 16: return PyExc_ImportError;
    case 17: return PyExc_UnicodeDecodeError;
    case 18: return PyExc_ArithmeticError;
    case 19: return PyExc_LookupError;
    case 20: return PyExc_AssertionError;
    case 21: return PyExc_FileNotFoundError;
    case 22: return PyExc_PermissionError;
    case 23: return PyExc_Warning;
    case 24: return PyExc_UserWarning;
    case 25: return PyExc_DeprecationWarning;
    case 26: return PyExc_RuntimeWarning;
    case 27: return PyExc_FutureWarning;
    case 28: return PyExc_KeyboardInterrupt;
    case 29: return PyExc_RecursionError;
    case 30: return PyExc_FileExistsError;
    case 31: return PyExc_IsADirectoryError;
    case 32: return PyExc_EOFError;
    default: return NULL;
    }
}

PyTypeObject *pytl_type(int which) {
    switch (which) {
    case 0: return &PyBaseObject_Type;
    case 1: return &PyType_Type;
    case 2: return &PyLong_Type;
    case 3: return &PyFloat_Type;
    case 4: return &PyBool_Type;
    case 5: return &PyUnicode_Type;
    case 6: return &PyBytes_Type;
    case 7: return &PyByteArray_Type;
    case 8: return &PyTuple_Type;
    case 9: return &PyList_Type;
    case 10: return &PyDict_Type;
    case 11: return &PySlice_Type;
    case 12: return &PyMemoryView_Type;
    case 13: return &PySet_Type;
    case 14: return &PyFrozenSet_Type;
    case 15: return &PyComplex_Type;
    case 16: return &PyRange_Type;
    default: return NULL;
    }
}

/* ---- function pointers as void* (imported once per signature, see ffi.rt) ---- */
void *pytl_fn(void *function) { return function; }

/* ---- modules: the PyModuleDef (and its PyObject header) stays in C ---- */
PyObject *pytl_module_create(const char *name, const char *doc) {
    PyModuleDef *def = calloc(1, sizeof(PyModuleDef));
    if (def == NULL) return PyErr_NoMemory();
    PyModuleDef_Base base = PyModuleDef_HEAD_INIT;
    def->m_base = base;
    def->m_name = name;   /* must outlive the module: callers pass string literals */
    def->m_doc = doc;
    def->m_size = -1;
    return PyModule_Create(def);
}

/* ---- instances of classes ---- */
PyObject *pytl_instance_alloc(PyTypeObject *type) {
    allocfunc alloc = (allocfunc)PyType_GetSlot(type, Py_tp_alloc);
    if (alloc == NULL) alloc = PyType_GenericAlloc;
    return alloc(type, 0);   /* zeroed, so payload == NULL */
}

/* Frees the memory of an instance whose payload is already dropped. */
void pytl_instance_free(PyObject *self) {
    PyTypeObject *type = Py_TYPE(self);
    freefunc release = (freefunc)PyType_GetSlot(type, Py_tp_free);
    release(self);
    Py_DecRef((PyObject *)type);   /* an instance of a heap type owns a reference to its type */
}

/* GC support of classes with an instance dict (the only Python references an instance owns itself):
 * tp_traverse visits the dict and the type (instances of heap types own a reference to it), tp_clear drops
 * the dict. They are C because tp_traverse calls the `visit` function pointer CPython passes. */
static int pytl_instance_traverse(PyObject *self, visitproc visit, void *arg) {
    Py_VISIT(((PytlInstance *)self)->dict);
    Py_VISIT((PyObject *)Py_TYPE(self));
    return 0;
}

static int pytl_instance_clear(PyObject *self) {
    /* Py_CLEAR without its inline Py_DECREF, which imports _Py_Dealloc under the 3.11 limited API. */
    PyObject *dict = ((PytlInstance *)self)->dict;
    ((PytlInstance *)self)->dict = NULL;
    Py_DecRef(dict);
    return 0;
}

/* 0: tp_traverse, 1: tp_clear of the functions above, as slot values. */
void *pytl_gc_slot(int which) {
    switch (which) {
    case 0: return (void *)pytl_instance_traverse;
    case 1: return (void *)pytl_instance_clear;
    default: return NULL;
    }
}

/* ---- interpreter state ---- */
extern int Py_IsFinalizing(void) __attribute__((weak));    /* stable ABI only since 3.13 */
extern int _Py_IsFinalizing(void) __attribute__((weak));   /* private, 3.7 - 3.12 */

int pytl_is_finalizing(void) {
    if (Py_IsFinalizing) return Py_IsFinalizing();
    if (_Py_IsFinalizing) return _Py_IsFinalizing();
    return 0;
}

/* GIL release. `*own_exit` is 1 when the interpreter was already finalizing while this thread still held
 * the GIL: then this thread is the finalizing thread and must get the GIL back. */
PyThreadState *pytl_save_thread(int *own_exit) {
    *own_exit = pytl_is_finalizing();
    return PyEval_SaveThread();
}

/* PyEval_RestoreThread ends any other thread with pthread_exit while the interpreter finalizes (before
 * 3.14), which must not unwind through Rattle frames. Park such a thread instead, as 3.14 does. */
void pytl_restore_thread(PyThreadState *state, int own_exit) {
    if (!own_exit) {
        while (pytl_is_finalizing()) pause();
    }
    PyEval_RestoreThread(state);
}

extern int PyGILState_Check(void) __attribute__((weak));   /* exported, but not in the limited API */

int pytl_gil_check(void) { return PyGILState_Check ? PyGILState_Check() : 1; }

/* 0: running interpreter's version, 1: version of the headers, 2: sizeof(PyObject) */
unsigned long pytl_abi(int which) {
    switch (which) {
    case 0: return Py_Version;
    case 1: return PY_VERSION_HEX;
    case 2: return sizeof(PyObject);
    default: return 0;
    }
}

/* A library has no environment on the Rattle side (std::env sees nothing). */
int pytl_env_flag(const char *name) {
    const char *value = getenv(name);
    return value != NULL && value[0] != '\0' && strcmp(value, "0") != 0;
}
