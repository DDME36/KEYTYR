"""Wait for the current control workers, then run the complete stronger-jerk corpus."""
import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent
CONTROL=HERE/'out-regression-qp08-j100'
CANDIDATE=HERE/'out-regression-qp08-j1000'


def write_json(path,value):
    pending=path.with_suffix('.pending.json')
    pending.write_text(json.dumps(value,indent=2)+'\n',encoding='utf-8')
    # Windows readers may briefly deny replacement; retain atomic writes and bound retries.
    for attempt in range(10):
        try:
            pending.replace(path)
            return
        except PermissionError:
            if attempt==9:raise
            time.sleep(.05*(attempt+1))


def verify_sources(manifest):
    for name,digest in manifest['sourceHashes'].items():
        if hashlib.sha256((HERE/name).read_bytes()).hexdigest()!=digest:
            raise RuntimeError('numerical source changed: '+name)
    for name,digest in manifest['inputHashes'].items():
        if hashlib.sha256((HERE/'out'/f'{name}.motion.json').read_bytes()).hexdigest()!=digest:
            raise RuntimeError('control input changed: '+name)
    for name,digest in manifest.get('assetHashes',{}).items():
        if hashlib.sha256((HERE.parent/name).read_bytes()).hexdigest()!=digest:
            raise RuntimeError('calibration asset changed: '+name)


def attempts(folder,names):
    result={}
    for name in names:
        report=(folder/f'{name}.report.json').exists();failure=(folder/f'{name}.failure.json').exists()
        result[name]='conflicting' if report and failure else 'reported' if report else 'solver_failed' if failure else 'missing'
    return result


def wait_control(pids,tick):
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD];kernel.WaitForSingleObject.restype=wintypes.DWORD
    kernel.GetExitCodeProcess.argtypes=[wintypes.HANDLE,ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    handles={};codes={}
    try:
        for pid in pids:
            handle=kernel.OpenProcess(0x00100000|0x1000,False,pid)
            if handle:handles[pid]=handle
            elif ctypes.get_last_error()!=87:raise ctypes.WinError(ctypes.get_last_error())
            else:codes[pid]='already missing; require complete artifact coverage'
        active=set(handles)
        while active:
            for pid in list(active):
                state=kernel.WaitForSingleObject(handles[pid],1000)
                if state==0:
                    code=wintypes.DWORD();kernel.GetExitCodeProcess(handles[pid],ctypes.byref(code))
                    codes[pid]=int(code.value);active.remove(pid)
                elif state!=258:raise ctypes.WinError(ctypes.get_last_error())
            tick(sorted(active))
        return codes
    finally:
        for handle in handles.values():kernel.CloseHandle(handle)


def main(pids):
    if os.name!='nt':raise RuntimeError('this supervisor waits on Windows process handles')
    manifest=json.loads((CONTROL/'RUN-MANIFEST.json').read_text())
    names=sum(manifest['groups'],[])
    if len(names)!=14 or len(set(names))!=14:raise RuntimeError('control must cover fourteen distinct fixtures')
    if CANDIDATE.exists():raise RuntimeError('candidate output already exists; inspect it rather than launching a duplicate')
    verify_sources(manifest)
    state={'stage':'waiting-control','supervisorPid':os.getpid(),'controlPids':pids,'control':str(CONTROL),
           'candidate':str(CANDIDATE),'candidateJerkWeight':1000}
    status_path=CONTROL/'SUPERVISION.json'
    def tick(active):
        state['activeControlPids']=active;state['controlAttempts']=attempts(CONTROL,names)
        write_json(status_path,state)
    try:
        print('WAITING_CONTROL',pids,flush=True)
        state['controlExitCodes']=wait_control(pids,tick)
        tick([]);verify_sources(manifest)
        if any(value not in ['reported','solver_failed'] for value in state['controlAttempts'].values()):
            raise RuntimeError('control workers ended without complete unambiguous attempt coverage')
        CANDIDATE.mkdir();(CANDIDATE/'logs').mkdir();snapshot=CANDIDATE/'source-snapshot';snapshot.mkdir()
        for name in manifest['sourceHashes']:shutil.copy2(CONTROL/'source-snapshot'/name,snapshot/name)
        candidate={key:manifest[key] for key in ['iterations','groups','inputHashes','sourceHashes','assetHashes']}
        candidate.update({'status':'running','jerkWeight':1000,'baselineFolder':str(CONTROL),'jobs':[],
                          'scope':'All fourteen fixtures; identical frozen numerical source and inputs; change only jerk weight'})
        jobs=[];state['stage']='candidate-starting';state['candidateJobs']=candidate['jobs']
        for index,group in enumerate(manifest['groups']):
            log=CANDIDATE/'logs'/f'batch-{index}.log'
            command=[sys.executable,str(HERE/'trajectory-qp.py'),*group,'--iterations',str(manifest['iterations']),
                     '--jerk-weight','1000','--output',str(CANDIDATE)]
            with log.open('w',encoding='utf-8') as stream:
                process=subprocess.Popen(command,cwd=HERE,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW)
            jobs.append(process);candidate['jobs'].append({'pid':process.pid,'command':command,'log':str(log),'fixtures':group})
            write_json(CANDIDATE/'RUN-MANIFEST.json',candidate);write_json(status_path,state)
        write_json(CANDIDATE/'RUN-MANIFEST.json',candidate)
        state['stage']='candidate-running';state['candidateJobs']=candidate['jobs'];write_json(status_path,state)
        print('CANDIDATE_STARTED',[p.pid for p in jobs],flush=True)
        while any(process.poll() is None for process in jobs):
            state['candidateAttempts']=attempts(CANDIDATE,names);write_json(status_path,state);time.sleep(2)
        verify_sources(manifest);state['candidateExitCodes']=[process.returncode for process in jobs]
        state['candidateAttempts']=attempts(CANDIDATE,names)
        candidate['status']='terminal';candidate['attempts']=state['candidateAttempts'];write_json(CANDIDATE/'RUN-MANIFEST.json',candidate)
        command=[sys.executable,str(HERE/'compare-replay.py'),str(CANDIDATE),'--baseline',str(CONTROL)]
        comparison_hash=hashlib.sha256((HERE/'compare-replay.py').read_bytes()).hexdigest()
        with (CANDIDATE/'comparison-run.log').open('w',encoding='utf-8') as stream:
            result=subprocess.run(command,cwd=HERE,stdout=stream,stderr=subprocess.STDOUT)
        if hashlib.sha256((HERE/'compare-replay.py').read_bytes()).hexdigest()!=comparison_hash:
            raise RuntimeError('comparator changed while assessment ran')
        state['comparatorSha256']=comparison_hash
        shutil.copy2(HERE/'compare-replay.py',CANDIDATE/'comparison-source.py')
        state['comparisonExitCode']=result.returncode
        complete=all(value in ['reported','solver_failed'] for value in state['candidateAttempts'].values())
        state['stage']='comparison-failed' if result.returncode else 'finished-needs-assessment' if complete else 'candidate-incomplete'
        write_json(status_path,state);print(state['stage'],flush=True)
    except Exception as error:
        state['stage']='supervisor-failed';state['error']=str(error);write_json(status_path,state)
        raise


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wait-pid',type=int,action='append',required=True)
    main(parser.parse_args().wait_pid)
