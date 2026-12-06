# Vendored VERBATIM from google-deepmind/natural-plan @ ca76db336072ff8931db43bc1ca8d381038cf073,
# file evaluate_calendar_scheduling.py (functions hour_to_num, _parse_response, compute_solve_rate).
# Only the absl flag/main wrapper is omitted. tests/test_public_bench.py checks the function bodies are
# byte-identical to the official file whenever the downloaded copy is present.
#
# Copyright 2024 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Official Natural Plan calendar-scheduling evaluation logic (unchanged)."""

import re


def hour_to_num(hr_str):
  return float(hr_str.split(':')[0]) + (
      0.5 if hr_str.split(':')[1] == '30' else 0.0
  )


def _parse_response(response: str):
  """Parse the response.

  Returns a parsed suggested meeting time in (day, start_hour, end_hour).

  Args:
    response: Raw response from the model.

  Returns:
    A tuple of (day, start_hour, end_hour).
  """
  time_strs = re.findall(r'[A-Za-z]+, [0-9]+:[0-9]+ - [0-9]+:[0-9]+', response)
  if not time_strs:
    return '', -1, -1
  # If multiple matches are found, return the first one.
  time_str = time_strs[0]
  day, hour_str = (
      time_str.split(',')[0].strip(),
      time_str.split(',')[1].strip(),
  )
  start_hour, end_hour = (
      hour_str.split('-')[0].strip(),
      hour_str.split('-')[1].strip(),
  )
  return day, hour_to_num(start_hour), hour_to_num(end_hour)


def compute_solve_rate(responses: list[str], solutions: list[str]):
  """Computes solve rate by comparing model responses to golden solutions.

  Args:
    responses: A list of model responses.
    solutions: The corresponding list of golden solutions for the same tasks.

  Returns:
    A scalr solve rate.
  """
  solved_count = 0

  for r, s in zip(responses, solutions):
    r_day, r_start_hour, r_end_hour = _parse_response(r)
    s_day, s_start_hour, s_end_hour = _parse_response(s)
    if (
        r_day == s_day
        and r_start_hour == s_start_hour
        and r_end_hour == s_end_hour
    ):
      solved_count += 1
  return float(solved_count) / len(responses)
