#define Py_LIMITED_API 0x030B0000
/* npshim.c - makes NumPy ufuncs from native loops, without a NumPy header: the constructor is read from the table
 * behind numpy's `_UFUNC_API` capsule. Linked beside pyttle's own shim (the crate's `csrc` in rattle.toml). The
 * define above must stay the first line: it keeps the extension abi3. */
#include <Python.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>

typedef void (*pynp_loop)(char **, const Py_ssize_t *, const Py_ssize_t *, void *);
typedef PyObject *(*pynp_from_func_and_data)(pynp_loop *, void *const *, const char *, int, int, int, int,
                                             const char *, const char *, int);

/* The index of PyUFunc_FromFuncAndData in numpy/__ufunc_api.h, the same in NumPy 1.x and 2.x. */
#define PYNP_FROM_FUNC_AND_DATA 1
/* PyUFunc_None: the ufunc has no identity. */
#define PYNP_IDENTITY_NONE (-1)

/* Set by pynp_init, always to the same table. Atomic, because threads may import the module at the same moment. */
static _Atomic(void **) pynp_api = NULL;

/* Imports NumPy's umath module and keeps its ufunc API table. 0, or -1 with ImportError set. */
int pynp_init(void) {
    if (pynp_api != NULL) return 0;
    PyObject *umath = PyImport_ImportModule("numpy._core._multiarray_umath");
    if (umath == NULL) {
        PyErr_Clear();   /* NumPy 1.x */
        umath = PyImport_ImportModule("numpy.core._multiarray_umath");
    }
    if (umath == NULL) return -1;
    PyObject *capsule = PyObject_GetAttrString(umath, "_UFUNC_API");
    Py_DecRef(umath);
    if (capsule == NULL) return -1;
    void **table = (void **)PyCapsule_GetPointer(capsule, NULL);
    Py_DecRef(capsule);   /* the module keeps the capsule, and with it the table, alive */
    if (table == NULL) return -1;
    pynp_api = table;
    return 0;
}

/* A ufunc with one loop. `types` holds nin + nout NumPy type numbers; it is copied, as is the function pointer, into
 * memory that is never freed (NumPy keeps the pointers). `name` and `doc` must live forever. New reference, or NULL
 * with an exception set. */
PyObject *pynp_ufunc_new(pynp_loop loop, const char *types, int nin, int nout, const char *name, const char *doc) {
    if (pynp_api == NULL) {
        PyErr_SetString(PyExc_SystemError, "pynp_ufunc_new called before pynp_init");
        return NULL;
    }
    if (nin < 0 || nout < 1 || nin + nout > 32) {
        PyErr_SetString(PyExc_SystemError, "pynp_ufunc_new: bad operand count");
        return NULL;
    }
    pynp_loop *loops = malloc(sizeof(pynp_loop));
    void **data = calloc(1, sizeof(void *));
    char *copied = malloc((size_t)(nin + nout));
    PyObject *ufunc = NULL;
    if (loops != NULL && data != NULL && copied != NULL) {
        loops[0] = loop;
        memcpy(copied, types, (size_t)(nin + nout));
        pynp_from_func_and_data make = (pynp_from_func_and_data)pynp_api[PYNP_FROM_FUNC_AND_DATA];
        ufunc = make(loops, data, copied, 1, nin, nout, PYNP_IDENTITY_NONE, name, doc, 0);
    } else {
        PyErr_NoMemory();
    }
    if (ufunc == NULL) {   /* nothing kept the tables */
        free(loops);
        free(data);
        free(copied);
    }
    return ufunc;
}
