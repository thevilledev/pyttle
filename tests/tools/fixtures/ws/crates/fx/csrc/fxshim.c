#define Py_LIMITED_API 0x030B0000
#include <Python.h>

extern long long fx_answer(long long x);

static PyObject *fxshim_answer(PyObject *self, PyObject *arg) {
    (void)self;
    long long x = PyLong_AsLongLong(arg);
    if (x == -1 && PyErr_Occurred()) return NULL;
    return PyLong_FromLongLong(fx_answer(x));
}

static PyMethodDef fxshim_methods[] = {
    {"answer", fxshim_answer, METH_O, "2 x + 1, computed in Rattle."},
    {NULL, NULL, 0, NULL},
};

static struct PyModuleDef fxshim_def = {PyModuleDef_HEAD_INIT, "fx", "pyext.py self-test module.", -1, fxshim_methods};

PyObject *fxshim_create(void) { return PyModule_Create(&fxshim_def); }
