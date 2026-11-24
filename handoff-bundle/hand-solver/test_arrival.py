"""Check the arrival speed envelope on unevenly spaced MIDI samples."""
import unittest
import numpy as np

from arrival import limit_joint_speed


class ArrivalTest(unittest.TestCase):
    def test_limits_both_directions_without_changing_flat_joints(self):
        t=np.array([0.,.004,.018,.026,.042])
        angles=np.deg2rad([[0,40,7],[0,40,7],[40,0,7],[40,0,7],[40,0,7]])
        fixed=limit_joint_speed(angles,t)
        self.assertTrue((np.abs(np.rad2deg(np.diff(fixed,axis=0)))<=960*np.diff(t)[:,None]+1e-10).all())
        np.testing.assert_array_equal(fixed[:,2],angles[:,2])
        np.testing.assert_allclose(limit_joint_speed(fixed,t),fixed,atol=1e-15)


if __name__=='__main__':
    unittest.main()
