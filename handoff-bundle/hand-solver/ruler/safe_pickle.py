"""Load a pickle from outside the project without running arbitrary code: only NumPy array rebuilding is allowed."""
import pickle

ALLOWED = {('numpy.core.multiarray', '_reconstruct'), ('numpy._core.multiarray', '_reconstruct'), ('numpy', 'ndarray'), ('numpy', 'dtype'),
           ('numpy.core.multiarray', 'scalar'), ('numpy._core.multiarray', 'scalar'), ('collections', 'OrderedDict'),
           ('numpy._core.numeric', '_frombuffer'), ('numpy.core.numeric', '_frombuffer')}


class _U(pickle.Unpickler):
    def find_class(self, module, name):
        if (module, name) not in ALLOWED:
            raise pickle.UnpicklingError(f'blocked {module}.{name}')
        return super().find_class(module, name)


def load(path):
    with open(path, 'rb') as f:
        return _U(f).load()
