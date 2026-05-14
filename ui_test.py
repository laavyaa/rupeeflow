import asyncio
from rupeeflow.tui import RupeeFlowApp
from textual.geometry import Region

async def test_ui_alignment():
    app = RupeeFlowApp()
    async with app.run_test(size=(100, 30)) as pilot:
        print("--- UI Layout Analysis ---")
        await pilot.pause(0.5)
        
        screen_width = app.size.width
        print(f"Terminal Size: {app.size.width}x{app.size.height}")
        
        title = app.screen.query_one("#title")
        browse_container = app.screen.query_one("#file-picker-container")
        start_btn = app.screen.query_one("#start-btn")
        
        title_center = title.region.x + (title.region.width / 2)
        btn_center = start_btn.region.x + (start_btn.region.width / 2)
        
        print("\n[Loading Screen Elements]")
        print(f"Title Region: {title.region} -> Center X: {title_center}")
        print(f"Start Button Region: {start_btn.region} -> Center X: {btn_center}")
        print(f"Expected Center X: {screen_width / 2}")
        
        if abs(title_center - screen_width / 2) <= 1:
            print("[PASS] Title is perfectly centered!")
        else:
            print("[FAIL] Title is NOT centered.")
            
        if abs(btn_center - screen_width / 2) <= 1:
            print("[PASS] Start button is perfectly centered!")
        else:
            print("[FAIL] Start button is NOT centered.")

        print("\n[Testing File Picker Modal]")
        await pilot.click("#browse-btn")
        await pilot.pause(0.5)
        
        if app.screen.__class__.__name__ == "FilePickerModal":
            print("[PASS] Modal opened successfully.")
            dialog = app.screen.query_one("#picker-dialog")
            dialog_center = dialog.region.x + (dialog.region.width / 2)
            print(f"Dialog Region: {dialog.region} -> Center X: {dialog_center}")
            if abs(dialog_center - screen_width / 2) <= 1:
                print("[PASS] Modal Dialog is perfectly centered in the screen!")
            else:
                print("[FAIL] Modal Dialog is NOT centered.")
        else:
            print("[FAIL] Modal failed to open.")

if __name__ == "__main__":
    asyncio.run(test_ui_alignment())
