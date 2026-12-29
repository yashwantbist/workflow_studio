# AI Workflow Studio with a natural-language task agent

Describe a task in plain language to plan and run approved workflows. Upload a screen recording to generate a draft automatically, or teach a task live across desktop applications or in a dedicated browser. Review the learned targets, replay the workflow manually, then enable scheduling and local MCP access if appropriate. Browser runs save WebM videos. Desktop runs save MP4 videos.

This is a single-user desktop prototype with a local web interface. It runs independently of your existing AI-WORKFLOW-STUDIO backend. To keep it beside that project, place this entire folder at the repository root and keep its virtual environment separate. The first install downloads dependencies including bundled ONNX models. Analysis runs locally without an API key or cloud account. The OCR loader explicitly disables ONNX Runtime telemetry before loading the models.

## Upgrade from an earlier release

Stop the old server first. Extract this version into a fresh folder. The default data folder is shared with the previous release, so existing workflows and guides remain available. Back up the data folder before switching versions and update your local MCP configuration to use the new installation. Avoid running an older server against desktop workflows.

## Launch

Use a desktop with Python 3.11, 3.12 or 3.13, internet access for the first install and a desktop browser. Extract the ZIP first. The scripts create a local Python virtual environment and install Chromium with Playwright.

- **Windows** — Install Python with its Windows launcher, then open `start.bat`.
- **macOS or Linux** — Open Terminal in this folder and run `bash start.sh`. If your Linux distribution lacks browser libraries, install the dependencies reported by Playwright.
- Once the terminal shows that Studio is ready, open [http://127.0.0.1:8765](http://127.0.0.1:8765). Use this exact address. Leave the terminal open. Press Ctrl+C there to stop the service.

For a manual install, create a virtual environment, activate it and run these commands in the extracted folder.

```sh
python -m pip install -r requirements.txt
python -m playwright install chromium
python studio.py
```

## Give Studio a task in plain language

Open **Task agent** in the sidebar or **Ask the agent** on Workflows. No account or key is required for the built-in planner. Start with this example based on the included practice browser workflow.

> Please generate my weekly sales report for Canada.

1. Click **Plan task** or press Enter. Shift+Enter starts another instruction. Planning sends no desktop input. Only approved, nonempty desktop and browser workflows are eligible. Uploaded drafts must be reviewed first.
2. Check the names, apps, click targets, text, keys, and result checks. A match runs the **whole** recording. Pick **Change matches** to correct the selection. When the agent needs clarification, select an approved workflow for each goal and click **Review plan**. If an action is missing, record and approve it first. Assigning an unrelated workflow cannot add a missing capability.
3. For a desktop run, open the reviewed windows in their starting state on the primary display. Keep unrelated and sensitive content off screen. Choose **Approve and run** once for the sequence and move Studio aside during the countdown. Each desktop workflow uses real input and records the whole display.
4. **Stop plan** cancels the current workflow and skips the rest. Esc works during native replay. A failed action or result check also stops the sequence. Prior actions cannot be undone. Review each video in **Run history**. A completion status alone cannot guarantee a business outcome.

### Two-app practice task

Use the Orders and Notes practice apps described in the desktop section. Record and approve two short desktop workflows with both windows in their original layouts.

- Name the first **Weekly order summary** and click **Prepare summary** in Orders. Finish with F9.
- Name the second **Save notes draft**. Click the title field in Notes, press F8, type a sample title, then click **Save draft** and press F9. During review provide “Weekly report” as the saved value. Optionally set the last step’s expected text to “Draft saved”.

Reset both apps and enter this in **Task agent**.

> Prepare the weekly summary in Orders, then save a draft in Notes titled "Friday review".

Studio should propose three actions across the two workflows. The temporary title only changes this run. The original value stays “Weekly report”. The same request can also match a single multi-app recording covering both goals. Check its full action list.

### What the planner understands

- English requests up to 800 characters, with up to six goals. Use “then”, “followed by”, or separate lines to specify order. For example, “Run weekly sales report then save notes draft”. Adjacent goals matching the same recording are combined into one run. Split intentional repetitions into separate plans.
- To use an exact workflow name, write `Run "Weekly sales report"`. For a temporary value, add `titled "Friday review"` or `type "Friday review"`. Supply one short, printable, non-sensitive value per instruction, up to 250 characters. If several recorded text fields are eligible, choose the intended one. Values can never add a new field, key sequence, URL or window to a plan.
- The built-in matcher compares request terms with workflow names, app titles, recorded labels, and successful examples. It weights distinctive terms more heavily and recognizes common paraphrases. This is local retrieval and rule-based planning. It may misunderstand qualifiers or a complicated sequence. Always check the proposed order and text. Conditions, loops, deferred orders, arbitrary desktop actions and automatic data transfer between workflows are outside this planner. Schedule individual tested workflows separately.
- **Remember this wording after success** stores up to 12 example phrases per workflow after the entire sequence succeeds. Parsed temporary text is excluded. Other words in your request may be retained. Clear examples using **Forget phrases** on the Task agent page. Reviewing a workflow again clears its phrasing examples. Visual corrections have a separate memory.
- Plans expire in ten minutes and are single-use. A changed workflow requires a fresh plan. The runner reserves all participating workflows and executes them serially. Other runs cannot start during a plan. A schedule that comes due during a plan can be skipped. A temporary input cannot qualify the stored workflow for unattended use. Planning and approval are local Studio operations. They do not grant MCP access.
- Each workflow has a separate run record and video. The plan preview is held in process memory. Local recordings and screenshots may contain visible text, including temporary values. The usual unencrypted local storage precautions apply.

### Optional local language model

For broader requests you can connect an already installed, trusted local model. The package does not bundle a generative model. Set `STUDIO_AGENT_MODEL` to your installed model’s identifier before launching Studio. The model server must accept Chat Completions requests at `http://127.0.0.1:11434/v1/chat/completions` and return JSON text in `choices[0].message.content`. This optional adapter expects a loopback server without authentication.

- In PowerShell, run `$env:STUDIO_AGENT_MODEL="your-model-id"` then `.\start.bat` from this folder. On macOS or Linux use `STUDIO_AGENT_MODEL="your-model-id" bash start.sh`.
- Select **Use local language model** in Task agent. Studio sends the parsed goals, names and a limited selection of control labels, result text and app titles from up to 60 eligible workflows to the configured local service. It omits screenshots, videos and parsed temporary values. Use a service you trust and check its logging and data forwarding settings.
- The model can propose an ordered sequence for a broad goal. Its only permitted output is a JSON list of workflow numbers per goal, such as `{"matches":[[1,2]]}` for one two-workflow goal. Unknown numbers, extra fields and invalid structures are rejected. Invalid or unavailable replies fall back to the built-in matcher. Review the proposed actions before execution. Model-expanded sequences do not save wording examples. The adapter has automated tests using simulated model responses.

## Teach a desktop workflow

**Use a private test desktop first.** Desktop replay sends real mouse and keyboard events and records the whole primary screen. Hide notifications, unrelated windows, credentials and customer data. Use only software and content you have permission to automate. Recording cannot redact text that is visible on screen.

### Desktop setup

Use a normal, unlocked interactive desktop with Python, Tk and a working display. Run Studio as a standard user. A virtual server, SSH session without a display, locked machine or phone cannot control your computer this way.

| System | Setup and validation |
| --- | --- |
| Linux X11 | Verified with real pointer and keyboard events on an isolated X11 desktop and two native practice processes. Use an X11 login session. On Debian or Ubuntu, Tk, venv, Python development headers, Linux headers and a compiler may be needed to install the input libraries. Wayland is unsupported. |
| Windows | Includes a Win32 window adapter. Use standard Python with Tk. Keep the target apps at the same privilege level as Studio. Native Windows behavior was not tested here. |
| macOS | Includes a Quartz adapter. Use a Python build with Tk. Allow screen recording, accessibility and input monitoring for the host that runs Studio if prompted. Restart Studio after changing permissions. Native macOS behavior was not tested here. |

Set the primary display at the desktop origin. Use a consistent theme, language, resolution and application zoom. Avoid putting the target behind Studio or its upper-left status badge. You can verify Tk separately by running `python -m tkinter` in the activated virtual environment.

### Try the two-app example

1. Select **New recording → Teach a desktop workflow**. Enter “Weekly report draft” and choose **Open practice apps**. Arrange Orders and Notes side by side. These are offline practice processes. Saving a draft in this example changes the practice window only.
2. Return to Studio, read the consent box and start recording. Minimize Studio during the four-second countdown. Wait for the recording indicator.
3. In Orders, click **Prepare summary**. In Notes, click the empty title field near its label. Press **F8** to mark that click for typing, then enter “Weekly report”. Click **Save draft**. Pause briefly between actions.
4. Press **F9** to finish. Return to Studio and select **Review steps**. Compare each image and click marker with the intended app. Enter “Weekly report” in the field step. The recorder stores the F8 marker and the video without a transcript of your character keystrokes.
5. Remove unwanted actions and confirm the review. Excluded rows cannot run. If a necessary row is missing or ambiguous, record again with a more distinct visual target. Studio applies reviewed text after a click, followed by the listed keys.
6. Reset both practice windows and leave them visible. Try moving them to different positions. Choose **Run workflow → Start countdown** and minimize Studio. Do not touch the mouse or keyboard during replay.
7. Confirm both practice windows show the expected result. **Run history → Watch** opens the actual run video. A completed run means the actions were issued. You still need to verify the result.

**Stop control** with Esc, F9, the visible stop badge, the Stop button in Studio or the extreme upper-left corner of the primary display. A stop cannot reverse actions or recall input already issued. Do not use this build for payments, deleting data, sending messages, entering secrets, security prompts or any irreversible workflow.

### Automatically learn from an uploaded recording

1. Choose **New recording → Use an existing recording**. Select an MP4 or WebM, then **Upload and analyze**. The apps in the recording can be closed during analysis. Studio identifies likely actions and their locations automatically.
2. Wait for the local analysis to finish. You can check progress, cancel or retry in **Video library**. Successful analysis opens a separate draft. You can return to it through **View workflow** on the source recording.
3. Choose **Review steps**. Each row shows a timestamp, the estimated target, a confidence label and the signals behind the suggestion. Compare the dot, label, proposed text and key sequence with the video. The confidence words summarize evidence and are not measured probabilities.
4. Open the original applications in their starting state on your primary display. Give each window a unique title. Select **Match open apps**, then move Studio aside within four seconds. Studio compares the targets with one local screenshot held in memory. It sends no mouse or keyboard input during matching. If a control appears only partway through the task, select its app from the list. The agent will look for that control when it reaches the step.
5. Check the app for every action. Correct the click type, text and named keys if necessary. Clear text to drop a proposed entry. Uncheck spurious steps. If a required action is missing, try a clearer recording. For a difficult clip, **Video library → Watch → Mark manually** lets you create a separate workflow with up to 40 selected targets.
6. Confirm consent and select **Save and approve**. Use **Run workflow → Start countdown** to test on a reset desktop. Watch the output video to verify the result. An upload alone cannot run a task or enable scheduled or MCP access.

#### Included recordings

- **examples/Desktop-report.mp4** shows two native practice apps. Expect three pointer actions, Prepare summary, Draft title with “Weekly report”, and Save draft. To try matching, open **New recording → Teach a desktop workflow → Open practice apps**, then close the dialog without starting a recording. Leave both windows visible and return to your draft. Different operating systems, fonts and scaling can change the appearance. If the example does not match, record the same task on your own computer and import that clip.
- **examples/Visible-keyboard.mp4** is a synthetic detection example with an ordinary cursor, a field receiving “Ottawa North”, a visible [Tab] indicator, click sounds and an Add note button. Use this video to inspect the draft. The mock interface is only part of the clip.

#### What the analyzer can infer

Studio samples frames at eight observations per second. It combines pointer motion and pauses, click effects, button and field changes, growing text lines, and the timing of short sounds when present. Sounds can support a visual candidate. They cannot identify a key by themselves. Studio uses RapidOCR with local PP-OCRv6 models to read nearby labels, compare visible text before and after an action and recognize supported key indicators near the bottom of the screen. It learns a visual example for each target at the recording's original resolution. This process creates a workflow for that demonstration without retraining the OCR models or sending media to a hosted model.

- Use a clear, continuous recording at the same zoom and resolution as the replay desktop. Keep the cursor visible and allow a short pause between actions. A visible click effect or a key overlay such as [Tab] or [Enter] can improve detection. Audio is optional. There is no speech transcription.
- Inferred typing is the visible result in a single field. It cannot distinguish pasting from typing, reconstruct hidden shortcuts, recover masked characters or reliably separate edits from pre-existing text. Key indicators attach to the preceding action. The analyzer defaults to single left clicks. Change to right or double click during review if needed. Use live training for scrolling or dragging.
- Very fast interactions, small fonts, animated backgrounds, cropped footage and invisible UI feedback can cause missed or extra steps. Audio and visual timing are approximate. An empty result leaves the recording in the library. Try a shorter, clearer clip or use live training.
- Limit each file to 300 MB, 15 minutes and 80 candidate actions. Clips run through the analyzer one at a time with a 20-minute processing timeout. Video support depends on the local decoder and browser.
- Use trusted recordings with fictional or non-sensitive values. Studio attempts to withhold some sensitive text suggestions. This filter can miss sensitive information. Original video, audio, target images, recognized text and reviewed instructions remain on disk unencrypted. Deleting a source and deleting its workflow are independent. Remove both and check run history to clear saved copies.

### Desktop capabilities and limits

- Live training recognizes left, double and right clicks, vertical wheel movement and drags within a window. It captures a short list of named keys after a click and ignores ordinary character events. To enter text, mark a field with F8 during training or add text to a left click during review. Enter up to 250 printable characters and eight named keys per step. Allowed keys are Tab, Enter, Space, Home, End and the four arrows. Shortcuts, clipboard transfer and arbitrary scripting are not supported.
- The agent pairs actions with buffered pre-click frames. It learns a visual example from each local patch and nearby lookalikes. It widens the patch when it lacks detail. During replay it searches the matching app and exact window title at several scales, compares pixels, edges and local contrast, and rejects weak or ambiguous results. It rechecks visibility and position before acting and checks focus before typing. A window title is only a matching signal. This method can still choose incorrectly.
- Target apps must already be open and their controls visible. The agent does not launch arbitrary software, uncover hidden controls or plan new steps. It cannot reliably interact with transient menus, protected surfaces, changing content, complex drags, remote desktops or multiple displays. No general-purpose vision model is trained. The visual examples and their learned features are stored in the local targets directory.
- Desktop training lasts up to ten minutes or 100 actions. Replays time out after ten minutes. Native video is silent MP4, sampled at about eight frames per second. Desktop sessions use a separate process with a visible indicator. An abrupt crash or forced shutdown can leave partial local videos or targets.
- Scheduled and MCP runs require a successful manual test and separate unattended permission for that exact workflow. They share the same desktop, use real input and record the primary screen. Keep only trusted apps visible on a dedicated desktop, leave it unlocked and awake, keep Studio running and reset the starting state before each occurrence. A busy desktop job can cause the next scheduled run to be skipped. The MCP connector cannot author new steps or grant itself permission.

## Use the adaptive desktop agent

Open a reviewed desktop workflow, choose **Run workflow** and leave **Use the adaptive agent for this run** checked. This applies to desktop workflows learned from uploads or recorded live. The separate browser recorder still uses its DOM-based player. The agent observes the desktop only during a run. It follows your reviewed sequence and never generates new actions from instructions on the screen.

1. Restore the starting state and keep the approved windows visible. Choose **Start countdown** and move Studio aside. The visible badge shows progress. **Esc** stops the run.
2. Studio compares the current control with its recorded image and saved alternatives. If loading or layout motion interferes, it waits and searches again. It checks the target twice and verifies its window before input. When the appearance changes, local OCR can recover a simple left-click button from a unique, high-confidence label and a matching button outline. An automatic label match applies to this run only.
3. On a possible rename or an uncertain target, the desktop pauses. Compare the recorded control with the highlighted candidate. Click the intended location in the frozen preview to adjust the suggestion. This selection alone sends no input to the target application. If the application is missing or covered, restore it and select **Retry**. A missing or duplicate window title must be resolved before Studio can proceed.
4. **Use once** accepts this target for this run. **Learn and resume** remembers the new appearance after the entire run completes. Both options verify the target again on the live screen before acting. If you already know a step needs correction, select it under **Pause for a correction** before starting. Earlier steps still run normally. Use **Stop** if you are uncertain.
5. Open **Activity** on the workflow or in **Run history** to see what happened. Open **Memory** to compare the original with saved alternatives or forget one. Check the run video for the actual result.

### Check an outcome

In **Review steps**, fill in **Verify after this step** with a short, distinctive line that the same app will show after success. For example, use “Draft saved” after the final click in the Notes practice app. Leave it blank to skip this check. The agent waits for a single matching line, ignoring case and repeated spaces. An already visible line can satisfy a check, so choose text that appears only on success.

If the text is missing, the assisted runner pauses. Fix the issue in the app if possible, then choose **Retry** to check again. This never resends the prior click or keystrokes. An unsuccessful check stops unattended execution. Without an explicit check, completion means the reviewed inputs were sent. It cannot certify a business outcome.

### Practice a changed layout

- Teach or import the two-app report task with both practice windows set to **Original**. Save and approve the steps.
- In Orders choose **Rename**. Start an adaptive run. Verify that the proposed **Build summary** replaces **Prepare summary**. Choose **Learn and resume**. Check that the draft is saved.
- Reset both apps, keeping the renamed layout. Run again. Look for **Matched a learned correction** in Activity. Try **Restyle** in Notes to move the button while keeping its label. If the changed button affects the field above it, check the proposed field and confirm before typing. Choosing a layout resets that practice window.

### What is remembered

- Each step keeps the original and up to three approved visual corrections for its particular workflow, application and window title. The oldest alternative expires first. Text and keyboard actions stay as reviewed. Corrections do not transfer automatically to other workflows. Deleting the workflow removes its targets. Editing the app, click type, text or keys clears that step’s alternatives. Saved examples are local, unencrypted images and features. A run video can also show the review prompt.
- A failed or cancelled run cannot commit pending corrections. Forgetting a correction, using a new target, or relying on OCR fallback clears unattended permission and the schedule. Test again with the saved appearances before re-enabling scheduling or MCP. For a persistent restyle, use **Pause for a correction** and **Learn and resume** even if OCR could locate the label.
- Scheduled and MCP runs use reviewed visual examples only for targeting. They can wait for slow controls and perform configured result checks but cannot ask for or save corrections. They stop if a target is missing or ambiguous. Turning off adaptive assistance for a manual run likewise retains saved appearances and any required result checks.
- Input already sent cannot be undone. Studio does not automatically dismiss dialogs, change a window binding, retry a submission, infer a password or troubleshoot every application error. New keyboard destinations require review when visual matching fails. Scroll and drag targets use strict visual matching. Live OCR can misread text, overlook a duplicate or take several seconds. Individual review prompts expire after 90 seconds, with up to three repair attempts before input and two additional outcome checks. The full desktop run is still limited to ten minutes.

## Try the browser workflow

1. Play **Weekly sales report**, then click **Run workflow**. The practice site contains fictional data and is served by Studio. Check **Run history → Watch** to verify the generated report.
2. Select **New recording → Teach a browser workflow**. Name the task and select **Practice dashboard**. In the new window, choose **Last 30 days → Last 7 days → All regions → Canada → Generate report**. Use the recording pill to stop, or return to Studio and select **Finish**.
3. Open **Review steps**. Select a step beside the video to inspect its timing before review. Remove unwanted actions, supply any non-sensitive input values and approve. Check the start URL and page contents carefully. Approval enables real browser actions.
4. Run manually and verify the result in the output video. A completed run means that all recorded actions executed. The app cannot verify a business outcome such as a report being correct.
5. Choose **Schedule** after a successful test. Confirm unattended access only for trusted tasks. Choose hourly, daily or weekdays, set a time and check the time zone. Ottawa uses `America/Toronto`. One schedule per workflow is supported. Saving another replaces it.

Unattended access enables scheduling and the local stdio connector. Browser-connected assistants also need your approval for each workflow. To revoke both, disable MCP access for that workflow. Removing only the schedule leaves MCP access enabled. Editing the task or a failed or stopped run resets permission and clears the schedule. The bundled sample was tested during creation and is eligible for opt-in immediately.

### Record other windows

Select **New recording → Record a screen guide**. Your browser asks you to select a screen, tab or window. Stop sharing to save it in **Video library**. Studio estimates scene changes from samples of the video and adds jump points. Open a guide to view its markers or download the file. The browser chooses WebM or MP4 based on support. No audio is recorded. Choose **Analyze recording** in **Video library** to create a desktop draft from a guide.

## Connect an MCP client

### Schedule tasks from a desktop assistant

1. Start Studio with the updated launcher. Open **Schedules → Connect assistant** or **MCP connection**.
2. Choose a tested workflow and enable unattended runs. You can try the bundled **Weekly sales report** first. Enabling a workflow also makes it available to the separate local stdio connector described below.
3. Select **Continue with VS Code**, review the server installation in the desktop editor and start it. For other compatible desktop apps, select **Use another app**, copy the URL and add a Streamable HTTP MCP server in the app. The default address is `http://127.0.0.1:8765/mcp`.
4. When your browser opens, check the app and local return address. Select the workflows it may manage and click **Allow access**. Cancel any request you did not start. Studio uses the local workspace for consent. No Google account or API key is needed.
5. Ask “Schedule Weekly sales report every weekday at 8 AM in America/Toronto.” Open **Schedules** to verify the next run. The assistant can list shared workflows, replace one schedule per workflow or remove it. It cannot run a workflow directly or retrieve videos through this connection.

Keep Studio running and the computer awake. **Disconnect** revokes the app’s access immediately. Existing schedules continue until removed in **Schedules**. Disabling unattended access clears that schedule and invalidates prior approvals for the workflow. Reconnect to share more workflows or renew access after 30 days.

The endpoint requires an MCP client on this computer supporting OAuth dynamic registration, a port-specific HTTP loopback callback, resource indicators and S256 PKCE. It does not support cloud callbacks. Each browser request expires in five minutes and authorization codes are valid once for 60 seconds. Access tokens last up to one hour and refresh tokens rotate. Registration and grant records live in Studio’s local database. This single-user desktop app assumes trusted local OS access. Keep it on loopback.

### Advanced local stdio connector

Open **MCP connection → Advanced · Local stdio connector** in Studio and copy the generated configuration. It uses the absolute paths to your installed Python interpreter and the connector. Merge the workflow-studio entry into the existing mcpServers object of a trusted local desktop client that supports stdio. Restart that client and leave Studio running. If you move the folder, regenerate the config. The connector reads its token from the local data folder. Do not copy the token into a chat.

| Tool | Effect |
| --- | --- |
| `list_workflows` | Show opted-in workflows and their schedules |
| `run_workflow` | Queue an approved workflow and return a run ID |
| `get_run` | Return progress and a local video link once available |
| `schedule_workflow` | Set frequency, HH:MM time and IANA time zone |
| `remove_schedule` | Clear a recurring schedule |

Try “List my workflows. Run Weekly sales report once, wait until it finishes, and give me the video link.” Video links open on the host computer while Studio runs. This package includes a local MCP server for clients. It does not install a client or publish a remote endpoint.

## How browser recording works

- Studio records supported interactions in a dedicated Chromium window. It saves a sequence of control examples and timestamps. Each example contains a control type, accessible text when available and identifying attributes. It estimates how distinctive each attribute is by comparing it with other visible controls on that page.
- Replay uses weighted nearest-neighbour matching on the expected path. A changed position is acceptable. A missing, relabelled or ambiguous target stops execution. Adjacent scroll events are grouped. Text entry is represented by a field step. The reviewer supplies the stored value. A raw recording cannot train a general computer-use model here.
- Good candidates include routine page filtering, selecting a report period and opening a summary. Use trusted HTTPS pages with standard buttons, links, native dropdowns, page scrolling or simple fields. Fresh browser contexts do not inherit logins. Avoid authentication, CAPTCHA, embedded frames, cross-site redirects, multiple tabs, canvas controls, drag and drop, arbitrary shortcuts, local files and uploads. Browser downloads are not retained as business outputs.
- One recorder and one sequential replay worker run at a time. Each browser training session ends after 15 minutes or 200 actions. A screen guide stops at about 280 MB or 15 minutes. Replay has a 10-minute timeout. Stop requests cannot undo completed actions. Jobs already in flight may finish a step.
- The scheduler checks every five seconds. It skips jobs more than a minute overdue and does not overlap runs of the same workflow. Missing daylight-saving times are skipped, and only the first occurrence of a repeated time is used. Keep the computer awake with the service running. The Studio browser tab may be closed after recording.

## Local data and privacy

Keep private material off-screen. Visible text, including sensitive information, may appear in videos, labels, URLs and review fields. Record only material you have permission to capture. Avoid passwords, financial activity, messages, purchases and destructive actions. No automatic video redaction is provided.

Studio stores SQLite data, the connector key, target images, visual features and videos under `~/.ai-workflow-studio/studio-v2/`. Files are local and unencrypted. Check disk usage regularly. Delete individual runs from **Run history** or use the workflow options to remove a workflow and its history. Deleting learned steps leaves the original video intact. Interrupted browser sessions can leave orphaned media. The UI relies on a trusted OS account and loopback access. Local programs and other users on a shared machine may be able to access it. Do not expose the server to a network. A website can contact its own services during training or replay.

Optional environment variables include `STUDIO_HOME` for the data directory and `STUDIO_PORT` for the loopback port. Developers can set `STUDIO_CHROMIUM` to an existing Chromium executable when the Playwright video encoder is also installed.

## Development and verification

With the virtual environment active, run the following in this directory.

```sh
python -m unittest discover -s tests -v
python -m tests.scheduler
python tests/integration.py
```

The task tests cover matching, temporary values, optional model validation, single-use approval, cancellation and partial failures. The agent tests exercise ambiguous and renamed targets, correction memory, the manual review boundary, cancellation and outcome checks. The import tests run local OCR on both examples, verify native target resolution and check that drafts cannot run or enable unattended access. The scheduler and integration checks use temporary storage. The integration suite uses Chromium and real MCP HTTP and stdio clients. It checks browser approval, a schedule change and disconnection. It substitutes a synthetic video stream for the interactive OS share picker. Run `python -m tests.demo` only to regenerate the bundled practice video and steps, with a display available or STUDIO_TEST_HEADLESS set to 1. This last command overwrites the sample assets.

The app uses FastAPI, SQLite, Playwright, OpenCV, RapidOCR, ONNX Runtime, MSS, Tk, pynput, imageio-ffmpeg and the MCP Python SDK. The local frontend uses Inter and Lucide. Their licenses are included.
