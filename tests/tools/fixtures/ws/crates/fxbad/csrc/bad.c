/* Deliberately not limited-API: PyUnicode_AsUTF8 is outside the 3.11 stable ABI. */
#include <Python.h>

static struct PyModuleDef fxbad_def = {PyModuleDef_HEAD_INIT, "fxbad", NULL, -1, NULL};

PyObject *fxbad_create(void) {
    PyObject *module = PyModule_Create(&fxbad_def);
    if (module != NULL && PyUnicode_AsUTF8(PyModule_GetNameObject(module)) == NULL) return NULL;
    return module;
}
