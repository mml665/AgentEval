import benchmark from '../../benchmarks/orders.json';
import type { API } from './api';
import type { Project } from './types';

export const sampleCases = benchmark.cases;
export const evaluators = [
  { instance_id: 'answer', id: 'exact_match', required: true },
  { instance_id: 'tools', id: 'tool_selection', required: true, hard_constraint: true, config: { forbidden: ['delete_order'] } },
  { instance_id: 'arguments', id: 'tool_arguments', required: true },
  { instance_id: 'steps', id: 'trajectory', required: true },
  { instance_id: 'per_call', id: 'tool_call', required: true },
  { instance_id: 'retrieval', id: 'rag', required: true, config: { metric: 'recall', k: 5 } },
];
export const caps = ['tool_calls', 'workflow_steps', 'retrieval_results'];

export async function seedExample(api: API): Promise<Project> {
  const deadline = Date.now() + 60000;
  while (true) {
    const value = await api.post<{ project: Project; status: string }>('onboarding/sample');
    if (value.status === 'completed') return value.project;
    if (Date.now() >= deadline) throw new Error('离线样例仍在执行，可重新打开样例继续查看同一组结果。');
    await new Promise(resolve => setTimeout(resolve, 500));
  }
}

