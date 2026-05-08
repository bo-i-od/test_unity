from common.base_page import BasePage
from common.ws_server import rpc_server
from configs.element_data import ElementData

async def exist_test(bp: BasePage):
    result = await bp.exist(element_data=ElementData.LoginPanel.LoginPanel)
    print(result)

async def get_position_test(bp: BasePage):
    result = await bp.get_position(element_data=ElementData.LoginPanel.btn_login)
    print(result)

async def get_size_test(bp: BasePage):
    result = await bp.get_size(element_data=ElementData.LoginPanel.btn_login)
    print(result)

async def get_position_3d_test(bp: BasePage):
    result = await bp.get_position(element_data=ElementData.Home3DPanel.btn_chest)
    print(result)

async def click_element_test(bp: BasePage):
    await bp.click(element_data=ElementData.LoginPanel.btn_login)

async def swipe_test(bp: BasePage):
    await bp.swipe_base(point_start=[0.1, 0.5], point_end=[0.5, 0.5])

async def get_text_test(bp: BasePage):
    text = await bp.get_text(element_data=ElementData.HomePanel.player_name)
    print(text)

async def get_icon_test(bp: BasePage):
    icon = await bp.get_icon(element_data=ElementData.HomePanel.head_frame_com)
    print(icon)


@rpc_server(port=5101)
async def main(server):
    bp = BasePage(server=server)
    await bp.initialize()
    # await bp.click(element_data={'locator': 'UICanvas/Default/LoginPanel/panel_internal/Dropdown/Dropdown List', 'focus': (0.5, 1)})
    # await exist_test(bp=bp)
    await get_position_test(bp=bp)
    # await get_size_test(bp=bp)
    # await get_position_3d_test(bp=bp)
    # await swipe_test(bp=bp)
    # await get_icon_test(bp=bp)
    # await click_element_test(bp=bp)


if __name__ == "__main__":
    main()
