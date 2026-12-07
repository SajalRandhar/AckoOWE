from concurrent.futures import ThreadPoolExecutor


class PulseUpdates:
    def __init__(self, snapshots):
        self.snapshots = snapshots
        self.workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix='pulse-update')

    def schedule(self, scope, employee, model, version, build):
        job_id = self.snapshots.queue(scope, employee, model, version)
        if job_id:
            self.workers.submit(self.run, job_id, build)
        return job_id

    def run(self, job_id, build):
        if not self.snapshots.start(job_id):
            return
        try:
            self.snapshots.finish(job_id, build())
        except ValueError as error:
            self.snapshots.fail(job_id, str(error))
        except Exception:
            self.snapshots.fail(job_id, 'Update failed. The previous snapshot is still saved.')
