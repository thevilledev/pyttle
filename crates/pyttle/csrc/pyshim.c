#ifndef Py_TARGET_ABI3T
#define Py_LIMITED_API 0x030B0000
#endif
/* pyshim.c - the only C in a pyttle extension. Compiled into the image (Rattle build) or
 * linked into the cdylib (shadow build). Everything here needs a data symbol, a macro, a struct
 * layout that only the headers know, or a genuine C function address. The lines above must stay the
 * first ones: without them the object is not abi3. The `abi3t` flavor (tools/pyext.py --abi abi3t) is compiled with
 * -DPy_TARGET_ABI3T=0x030F0000 instead, under which objects are opaque; `#ifdef Py_TARGET_ABI3T` marks what differs.
 * Exactly the pytl_* functions below are exported. */
#include <Python.h>
#if PY_VERSION_HEX < 0x030C0000
#include <structmember.h>   /* PyMemberDef; Python.h has it from 3.12 on */
#endif
#include <pthread.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#ifdef Py_TARGET_ABI3T
#include <stdatomic.h>
#endif

/* ---- layouts that the Rattle side mirrors with #[repr(C)] ---- */
#ifdef Py_TARGET_ABI3T
/* What a class adds to its base: PyObject_GetTypeData finds it. The Rattle side reads `payload` and `borrow` as
 * atomics. */
typedef struct {
    void *payload;        /* Box<T> of the Rattle value, or NULL */
    Py_ssize_t borrow;    /* 0 free, >0 shared borrows, -1 exclusive */
    PyObject *weaklist;   /* used only when the class has `weakref` */
    PyObject *dict;       /* used only when the class has `dict` */
} PytlInstance;

_Static_assert(sizeof(PytlInstance) == 32, "instance layout");
_Static_assert(offsetof(PytlInstance, payload) == 0, "payload offset");
_Static_assert(offsetof(PytlInstance, borrow) == 8, "borrow offset");
_Static_assert(offsetof(PytlInstance, weaklist) == 16, "weaklist offset");
_Static_assert(offsetof(PytlInstance, dict) == 24, "dict offset");
_Static_assert(Py_RELATIVE_OFFSET == 8, "Py_RELATIVE_OFFSET");
_Static_assert(Py_tp_token == 83, "Py_tp_token");
_Static_assert(sizeof(PyCriticalSection) == 16, "PyCriticalSection");
#else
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
#endif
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

/* ---- modules ---- */
#ifdef Py_TARGET_ABI3T
/* A submodule. The main module of a file comes from pytl_module_slots. */
PyObject *pytl_module_create(const char *name, const char *doc) {
    PyObject *module = PyModule_New(name);
    if (module != NULL && doc != NULL && PyModule_SetDocString(module, doc) < 0) {
        Py_DecRef(module);
        return NULL;
    }
    return module;
}

/* What the export hook PyModExport_NAME returns. The array is made anew for each import and kept: imports of one file
 * under two names may run at the same time. */
void *pytl_module_slots(const char *name, const char *doc, int (*exec)(PyObject *), int gil_used) {
    PyABIInfo_VAR(abi_info);
    const PySlot made[] = {
        PySlot_STATIC_DATA(Py_mod_abi, &abi_info),
        PySlot_STATIC_DATA(Py_mod_name, (void *)name),
        PySlot_FUNC(Py_mod_exec, exec),
        PySlot_DATA(Py_mod_gil, gil_used ? Py_MOD_GIL_USED : Py_MOD_GIL_NOT_USED),
        /* Classes and cells are statics of the file. */
        PySlot_DATA(Py_mod_multiple_interpreters, Py_MOD_MULTIPLE_INTERPRETERS_NOT_SUPPORTED),
        PySlot_STATIC_DATA(Py_mod_doc, (void *)doc),   /* left out if NULL: it is the last one */
        PySlot_END
    };
    PySlot *slots = malloc(sizeof(made));
    if (slots == NULL) return PyErr_NoMemory();
    memcpy(slots, made, sizeof(made));
    if (doc == NULL) slots[sizeof(made) / sizeof(made[0]) - 2] = slots[sizeof(made) / sizeof(made[0]) - 1];
    return slots;
}
#else
/* The PyModuleDef (and its PyObject header) stays in C. */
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
#endif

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
#ifdef Py_TARGET_ABI3T
/* The Py_tp_token of every class of this file: its address leads from an instance, which may be one of a Python
 * subclass, to the class whose data it is. */
static char pytl_token_here;

void *pytl_token(void) { return &pytl_token_here; }

/* Weak, though every CPython that this flavor supports has them: an older one that is given the file under another name
 * shall get as far as the ImportError of pytl_refuse_init. */
#pragma weak PyType_GetBaseByToken_DuringGC
#pragma weak PyObject_GetTypeData_DuringGC

/* The collector has stopped all other threads during a traversal, and nobody else can reach what it clears. Only the
 * _DuringGC functions may be called from tp_traverse. */
static PytlInstance *pytl_data(PyObject *self) {
    PyTypeObject *class = NULL;
    if (PyType_GetBaseByToken_DuringGC(Py_TYPE(self), &pytl_token_here, &class) != 1) return NULL;
    return PyObject_GetTypeData_DuringGC(self, class);
}

static int pytl_instance_traverse(PyObject *self, visitproc visit, void *arg) {
    PytlInstance *data = pytl_data(self);
    if (data != NULL) Py_VISIT(data->dict);
    Py_VISIT((PyObject *)Py_TYPE(self));
    return 0;
}

static int pytl_instance_clear(PyObject *self) {
    PytlInstance *data = pytl_data(self);
    if (data != NULL) {
        PyObject *dict = data->dict;
        data->dict = NULL;
        Py_DecRef(dict);
    }
    return 0;
}
#else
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
#endif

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

static void pytl_park(void *unused) {
    (void)unused;
    for (;;) pause();
}

/* PyEval_RestoreThread ends any other thread with pthread_exit while the interpreter finalizes (before
 * 3.14), which must not unwind through Rattle frames. Park such a thread instead, as 3.14 does. The interpreter may
 * also begin to finalize while the thread waits for the GIL in there: then pthread_exit comes as far as the cleanup
 * handler of this frame, and that never returns. */
void pytl_restore_thread(PyThreadState *state, int own_exit) {
    if (Py_Version >= 0x030E0000 || own_exit) {
        PyEval_RestoreThread(state);
        return;
    }
    while (pytl_is_finalizing()) pause();
    pthread_cleanup_push(pytl_park, NULL);
    PyEval_RestoreThread(state);
    pthread_cleanup_pop(0);
}

extern int PyGILState_Check(void) __attribute__((weak));   /* exported, but not in the limited API */

int pytl_gil_check(void) { return PyGILState_Check ? PyGILState_Check() : 1; }

extern PyThreadState *PyThreadState_GetUnchecked(void) __attribute__((weak));    /* since 3.13, not in the limited API */
extern PyThreadState *_PyThreadState_UncheckedGet(void) __attribute__((weak));   /* private, before that */

/* Before 3.12 the second function tells of whichever thread has the GIL, so its answer is compared with this thread's
 * own state. In doubt the answer is 0. */
int pytl_attached(void) {
    if (PyThreadState_GetUnchecked) return PyThreadState_GetUnchecked() != NULL;
    if (!_PyThreadState_UncheckedGet) return 0;
    PyThreadState *state = _PyThreadState_UncheckedGet();
    return state != NULL && state == PyGILState_GetThisThreadState();
}

/* ---- the C stack, as CPython 3.14 and later see it (Rattle build only) ----
 * From 3.14 on, CPython compares the stack pointer with limits it keeps per thread: below them it raises
 * RecursionError, and puts off the deallocation of containers. Rattle code entered from C, and the C code it calls,
 * run on a stack of the module's own, for which those limits mean nothing: a deep recursion would overflow it, and
 * containers would pile up. So every entry point tells CPython about its stack, and undoes that on the way out.
 * The functions for it are not in the limited API; 3.14.0 does not have them. */
extern int PyUnstable_ThreadState_SetStackProtection(PyThreadState *, void *, size_t) __attribute__((weak));
extern void PyUnstable_ThreadState_ResetStackProtection(PyThreadState *) __attribute__((weak));

/* Kept free above the stack's limit, for the frames of an entry point that CPython calls just before its own limit: a
 * quarter of the stack, at most this much. */
#define PYTL_STACK_ROOM ((uintptr_t)256 * 1024)
/* The least that CPython can be told about: 48 KiB, twice that in a debug build. */
#define PYTL_STACK_LEAST ((uintptr_t)96 * 1024)
#define PYTL_STACK_KEY "pyttle.stack_key.v1"

/* The stack that CPython knows about on this thread, for every pyttle module of the process: one may be called from
 * Python code that runs on the stack of another. Both are 0 on the thread's own stack. */
typedef struct {
    uintptr_t base;
    uintptr_t top;
} PytlStack;

/* What an entry point keeps between pytl_stack_enter and pytl_stack_leave. */
typedef struct {
    PytlStack outer;   /* what CPython knew before */
    PytlStack *known;
    PyThreadState *state;
} PytlEntry;
_Static_assert(sizeof(PytlEntry) == 32, "PytlEntry");

static pthread_key_t pytl_stack_key;
#ifdef Py_TARGET_ABI3T
static atomic_int pytl_stack_ready;   /* set after the key; several modules of the file may be imported at once */

/* 0, or -1 with an exception set. Threads that come here together agree on the key that is in the dict first. */
static int pytl_stack_init(void) {
    if (atomic_load(&pytl_stack_ready)) return 0;
    PyObject *shared = PyInterpreterState_GetDict(PyInterpreterState_Get());   /* borrowed; it is never replaced */
    PyObject *name = PyUnicode_InternFromString(PYTL_STACK_KEY);
    PyObject *number = NULL, *kept = NULL;
    pthread_key_t key;
    int made = 0;
    if (shared == NULL || name == NULL || PyDict_GetItemRef(shared, name, &kept) < 0) goto done;
    if (kept == NULL) {
        made = pthread_key_create(&key, free) == 0;
        if (!made) {
            PyErr_NoMemory();
            goto done;
        }
        number = PyLong_FromSsize_t((Py_ssize_t)key);
        if (number == NULL) goto done;
        int found = PyDict_SetDefaultRef(shared, name, number, &kept);
        if (found < 0) goto done;
        if (found == 0) made = 0;   /* ours is the one */
    }
    long chosen = PyLong_AsLong(kept);
    if (chosen == -1 && PyErr_Occurred()) goto done;
    pytl_stack_key = (pthread_key_t)chosen;   /* the same number, whichever thread stores it */
    atomic_store(&pytl_stack_ready, 1);
done:
    if (made) pthread_key_delete(key);
    Py_DecRef(kept);
    Py_DecRef(number);
    Py_DecRef(name);
    if (atomic_load(&pytl_stack_ready)) return 0;
    if (!PyErr_Occurred()) PyErr_SetString(PyExc_SystemError, "pyttle: no interpreter dict");
    return -1;
}
#else
static int pytl_stack_ready;

/* 0, or -1 with an exception set. */
static int pytl_stack_init(void) {
    if (pytl_stack_ready) return 0;
    PyObject *shared = PyInterpreterState_GetDict(PyInterpreterState_Get());   /* borrowed */
    PyObject *name = PyUnicode_InternFromString(PYTL_STACK_KEY);
    if (shared == NULL || name == NULL) goto fail;
    PyObject *number = PyDict_GetItemWithError(shared, name);   /* borrowed */
    if (number != NULL) {
        pytl_stack_key = (pthread_key_t)PyLong_AsLong(number);
    } else if (!PyErr_Occurred()) {
        if (pthread_key_create(&pytl_stack_key, free) != 0) {
            PyErr_NoMemory();
        } else if ((number = PyLong_FromSsize_t((Py_ssize_t)pytl_stack_key)) != NULL) {
            PyDict_SetItem(shared, name, number);
            Py_DecRef(number);
        }
    }
    if (PyErr_Occurred()) goto fail;
    Py_DecRef(name);
    pytl_stack_ready = 1;
    return 0;
fail:
    Py_DecRef(name);
    if (!PyErr_Occurred()) PyErr_SetString(PyExc_SystemError, "pyttle: no interpreter dict");
    return -1;
}
#endif

/* `limit` is the lowest address that Rattle code may use of the stack we are on. */
__attribute__((visibility("hidden"), used)) int pytl_stack_enter_at(PytlEntry *entry, uintptr_t limit) {
    uintptr_t here = (uintptr_t)__builtin_frame_address(0);
    PytlStack *known = pthread_getspecific(pytl_stack_key);
    if (known != NULL && known->base <= here && here < known->top) return 0;   /* a nested call on the same stack */
    if (known == NULL) {
        known = calloc(1, sizeof(PytlStack));
        if (known == NULL || pthread_setspecific(pytl_stack_key, known) != 0) {
            free(known);
            return 0;
        }
    }
    uintptr_t left = here > limit ? here - limit : 0;
    uintptr_t room = left / 4 < PYTL_STACK_ROOM ? left / 4 : PYTL_STACK_ROOM;
    if (left - room < PYTL_STACK_LEAST) return 0;   /* a tiny `stack` in rattle.toml, or the end of one */
    entry->outer = *known;
    entry->known = known;
    entry->state = PyThreadState_Get();
    known->base = limit + room;
    known->top = here;
    PyUnstable_ThreadState_SetStackProtection(entry->state, (void *)known->base, known->top - known->base);
    return 1;
}

/* Called first by an entry point of the Rattle build, with the GIL: 1 if CPython did not know the stack we are on, and
 * then `pytl_stack_leave` must follow with the same `entry`. Rattle code keeps its stack's limit in r15, which its
 * calls to C leave as it is; so this passes r15 on before a compiler may use it for something else. */
__attribute__((naked)) int pytl_stack_enter(PytlEntry *entry __attribute__((unused))) {
    __asm__("movq %r15, %rsi\n\tjmp pytl_stack_enter_at");
}

void pytl_stack_leave(const PytlEntry *entry) {
    PytlStack outer = entry->outer;
    *entry->known = outer;
    if (outer.top != 0) {
        PyUnstable_ThreadState_SetStackProtection(entry->state, (void *)outer.base, outer.top - outer.base);
    } else {
        PyUnstable_ThreadState_ResetStackProtection(entry->state);
    }
}

/* ---- the interpreters that a module runs on ---- */
/* 0: running interpreter's version, 1: version of the headers, 2: sizeof(PyObject), or 0 where it is opaque */
unsigned long pytl_abi(int which) {
    switch (which) {
    case 0: return Py_Version;
    case 1: return PY_VERSION_HEX;
#ifndef Py_TARGET_ABI3T
    case 2: return sizeof(PyObject);
#endif
    default: return 0;
    }
}

/* A library has no environment on the Rattle side (std::env sees nothing). */
int pytl_env_flag(const char *name) {
    const char *value = getenv(name);
    return value != NULL && value[0] != '\0' && strcmp(value, "0") != 0;
}

/* Raises ImportError. CPython would make the exception by a call that checks the stack, which ends the process on the
 * versions refused for that; so this makes it by hand. */
static int pytl_refuse(const char *message) {
    PyTypeObject *type = (PyTypeObject *)PyExc_ImportError;
    newfunc create = (newfunc)PyType_GetSlot(type, Py_tp_new);
    initproc init = (initproc)PyType_GetSlot(type, Py_tp_init);
    PyObject *text = PyUnicode_FromStringAndSize(message, (Py_ssize_t)strlen(message));
    PyObject *arguments = PyTuple_New(1);
    if (text != NULL && arguments != NULL) {
        PyTuple_SetItem(arguments, 0, text);   /* takes `text` */
        PyObject *error = create(type, arguments, NULL);
        if (error != NULL && init(error, arguments, NULL) == 0) PyErr_SetObject(PyExc_ImportError, error);
        Py_DecRef(error);
    }
    Py_DecRef(arguments);
    return -1;
}

/* The first thing a module's init function calls. `own_stack` is 1 in the Rattle build. Returns 0, or 1 if every entry
 * point has to call pytl_stack_enter, or -1 with an exception set, and then nothing else may be called: the
 * interpreter may have another object header than the one compiled in here, so this uses functions only. */
#ifdef Py_TARGET_ABI3T
#define PYTL_NEEDS_315 "pyttle: this file is built for abi3t, which needs CPython 3.15 or later"
#endif

int pytl_check_interpreter(int own_stack) {
#ifdef Py_TARGET_ABI3T
    if (Py_Version < 0x030F0000) return pytl_refuse(PYTL_NEEDS_315);
#else
    if (Py_Version < 0x030B0000) return pytl_refuse("pyttle needs CPython 3.11 or later");
    PyObject *flags = PySys_GetObject("abiflags");   /* borrowed */
    const char *text = flags == NULL ? NULL : PyUnicode_AsUTF8AndSize(flags, NULL);
    if (text == NULL) PyErr_Clear();
    if (text != NULL && strchr(text, 't') != NULL) {
        return pytl_refuse("pyttle: this file is built for abi3, which free-threaded builds do not have; "
                           "build it with --abi abi3t for CPython 3.15t or later");
    }
#endif
    if (!own_stack || Py_Version < 0x030E0000) return 0;
    if (Py_Version >= 0x03100000 && !pytl_env_flag("PYTTLE_ALLOW_NEWER")) {
        return pytl_refuse("pyttle: CPython 3.16 and later are not yet supported by the Rattle build "
                           "(PYTTLE_ALLOW_NEWER=1 overrides)");
    }
    if (!PyUnstable_ThreadState_SetStackProtection || !PyUnstable_ThreadState_ResetStackProtection) {
        return pytl_refuse("pyttle: the Rattle build needs CPython 3.14.1 or later; 3.14.0 takes its stack for an "
                           "overflow");
    }
    return pytl_stack_init() < 0 ? -1 : 1;
}

#ifdef Py_TARGET_ABI3T
/* PyInit_NAME of this flavor. CPython 3.15 and later find PyModExport_NAME first. */
PyObject *pytl_refuse_init(void) {
    pytl_refuse(Py_Version < 0x030F0000 ? PYTL_NEEDS_315 : "pyttle: this file has no PyModExport hook for that name");
    return NULL;
}
#endif
