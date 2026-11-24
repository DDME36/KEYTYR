import torch
from gpu_refine import distal_curl_deg

def test_past_vertical():
    angles=torch.deg2rad(torch.tensor([45.,70.,90.,110.,135.]))
    for sign in (-1.,1.):
        distal=torch.stack((sign*angles.cos(),-angles.sin(),torch.zeros_like(angles)),dim=-1)[None].requires_grad_()
        actual=distal_curl_deg(distal,torch.tensor([[sign,.1,0.]]))
        torch.testing.assert_close(actual[0],torch.rad2deg(angles))
        actual.sum().backward()
        assert torch.isfinite(distal.grad).all()

if __name__=='__main__':
    test_past_vertical()
